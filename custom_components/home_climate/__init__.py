"""Home Climate in Home Assistant: rounds that show the house to the climate core and carry out what it wants.

What the house is (rooms, floors, heat pump, towel rail, weather) is the profile in the entry's options; without it
there are no rounds. A rule's commands are only shown until its switch is on.
"""
import asyncio
import dataclasses
import datetime
import logging
from collections.abc import Callable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON, Platform, UnitOfTemperature
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import ConfigEntryError, HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from . import learned
from .climate import Command, Decision, Memory, Snapshot, decide
from .const import (
    ATTR_SINCE, CALL_SECONDS, CONF_PROFILE, DOMAIN, EPISODES_KEY, EPISODES_VERSION, FETCH_RETRY_SECONDS, FETCH_SECONDS,
    FORECAST_KEY, FORECAST_VERSION, LEARNED_KEY, LEARNED_SAVE_SECONDS, LEARNED_VERSION, MINUTES_AN_HOUR,
    NOT_CONFIGURED_REASON, ROUND_SECONDS, SECONDS_A_MINUTE, SERVICE_EPISODES, SHOWN_NAMES, SHOWN_UNIQUE_ID,
    STATE_INCOMPLETE, STATE_NOT_CONFIGURED, STATE_OK, STATE_SHADOW, STATUS_UNIQUE_ID, STORAGE_KEY, STORAGE_VERSION,
    SWITCH_UNIQUE_ID, TRACE_SAVE_SECONDS,
)
from .episodes import episode_to_json, observe, opened_from_json, opened_to_json
from .forecast import Hour, Place, Point
from .profile import Profile, ProfileError, parse_profile
from .snapshot import (
    Fetched, Incomplete, Seen, build, ended_since, failed_attributes, forecast_attributes, forecast_hours,
    memory_from_json, memory_to_json, plans, round_attributes, sample, service_calls, trace_from_json, trace_point,
    trace_to_json, traced, weather_ahead, with_preheat,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR, Platform.SWITCH]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


class Journal:
    """The episodes, open and finished, and their file. Whatever fails here is logged and stops nothing."""

    def __init__(self, hass: HomeAssistant, profile: Profile) -> None:
        self._profile = profile
        self._store: Store[dict[str, Any]] = Store(hass, EPISODES_VERSION, EPISODES_KEY)
        self._opened = {}
        self._finished: list[dict[str, Any]] = []  # in JSON form, as they are stored and shown
        self._unsaved = False  # also after a failed save: the next round tries again
        self._loaded = False  # while False nothing is recorded: a save would overwrite the episodes not read

    async def load(self) -> None:
        try:
            stored = await self._store.async_load()
            if stored is not None:
                self._opened, self._finished = opened_from_json(stored["open"]), stored["finished"]
            self._loaded = True
        except Exception:
            _LOGGER.exception("The episodes were not read; none are recorded until the integration is reloaded")

    async def record(self, states: dict[str, Seen], snapshot: Snapshot, decision: Decision) -> None:
        """Shows the round to the journal and saves what changed."""
        if not self._loaded:
            return
        try:
            opened, finished = observe(self._opened, sample(self._profile, states, snapshot, decision))
            if finished or opened != self._opened:
                self._finished += [episode_to_json(episode) for episode in finished]
                self._opened, self._unsaved = opened, True
            if self._unsaved:
                await self._store.async_save({"open": opened_to_json(self._opened), "finished": self._finished})
                self._unsaved = False
        except Exception:
            _LOGGER.exception("The round was not recorded in the journal of episodes")

    def attributes(self) -> dict[str, Any]:
        """What the status shows of the journal."""
        return {"episodes_open": len(self._opened), "episodes_finished": len(self._finished),
                "last_episode": self._finished[-1] if self._finished else None}

    def response(self, since: datetime.datetime | None) -> dict[str, Any]:
        """The open episodes and those finished at or after `since`, a local time without a zone."""
        if not self._loaded:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="episodes_not_read")
        return {"open": list(opened_to_json(self._opened).values()), "finished": ended_since(self._finished, since)}


class Learning:
    """What the rooms recorded and learned, their lessons and its file. Whatever fails here is logged and leaves the
    plans of the user's models in force. A house in which no room learns reads, keeps and writes nothing."""

    def __init__(self, hass: HomeAssistant, entry: "HomeClimateConfigEntry", profile: Profile) -> None:
        self._hass, self._entry, self._profile = hass, entry, profile
        self._store: Store[dict[str, Any]] = Store(hass, LEARNED_VERSION, LEARNED_KEY)
        self.knowledge: dict[str, learned.Knowledge] = {}
        self._active = False  # while False nothing is recorded: before the file was read, and once it is unloaded
        self._save_due = False
        self._teaching = False  # one lesson at a time: each keeps a processor busy for seconds
        self.shown: dict[str, dict[str, Any]] = {}  # by room, of the round that runs

    async def load(self) -> None:
        if not self._profile.learning_rooms:
            return
        try:
            stored = await self._store.async_load()
            if stored is not None:
                self.knowledge = learned.knowledge_from_json(stored)
            self._active = True
        except Exception:
            _LOGGER.exception("What the rooms learned was not read; nothing is recorded until the integration is "
                              "reloaded")

    def note(self, states: dict[str, Seen], snapshot: Snapshot, fetched: Fetched | None, now: datetime.datetime,
             place: Place) -> None:
        """Adds the round to the histories, and begins a lesson when one is due."""
        if not self._active:
            return
        try:
            self.knowledge = {
                name: learned.noted(self._profile, states, snapshot, name, now, fetched,
                                    self.knowledge.get(name, learned.NOTHING))
                for name in self._profile.learning_rooms}
            self._save_later()
            pupil = next((name for name, known in self.knowledge.items() if learned.due(known, now)), None)
            if pupil is not None and not self._teaching:
                self._teaching = True
                self._entry.async_create_background_task(
                    self._hass, self._teach(pupil, now, place), f"{DOMAIN} lesson")
        except Exception:
            _LOGGER.exception("The round was not recorded for learning")

    async def _teach(self, name: str, now: datetime.datetime, place: Place) -> None:
        """One lesson, in a thread; its result joins what the rounds recorded meanwhile."""
        known = self.knowledge[name]
        try:
            known = await self._hass.async_add_executor_job(
                learned.taught, known, self._profile.rooms[name], place, now)
        except Exception as error:
            _LOGGER.exception("The lesson of %s failed; the next one is in a day", name)
            known = learned.failed(known, f"{type(error).__name__}: {error}", now)
        finally:
            self._teaching = False
        if self._active:
            self.knowledge[name] = dataclasses.replace(known, history=self.knowledge[name].history)
            self._save_later()

    def preferred(self, snapshot: Snapshot, weather: list[Hour], given: dict[str, dict[str, Any]],
                  now: datetime.datetime, place: Place) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
        """The plans to use, a learned one in the place of the given where it may be, and all learned ones."""
        self.shown = {}
        if not self._active:
            return given, {}
        used, made = given, {}
        try:
            plans_learned = learned.learned_plans(self._profile, snapshot, self.knowledge, weather, now, place)
            used, made = learned.chosen(self._profile, self.knowledge, given, plans_learned), plans_learned
        except Exception:
            _LOGGER.exception("The round made no learned plans; those of the profile's models hold")
        try:
            self.shown = learned.learned_attributes(self._profile, self.knowledge, made)
        except Exception:
            _LOGGER.exception("What the rooms learned is not shown")
        return used, made

    def with_waits(self, snapshot: Snapshot, made: dict[str, dict[str, Any]], now: datetime.datetime) -> Snapshot:
        """The snapshot with the begun preheats that these learned plans put off, or as it came when that fails."""
        try:
            return learned.with_waits(snapshot, self._profile, self.knowledge, made, now)
        except Exception:
            _LOGGER.exception("No begun preheat was put off")
            return snapshot

    def _save_later(self) -> None:
        """As in `Forecasts`: asking again before a write is made would put it off."""
        if not self._save_due:
            self._store.async_delay_save(self._stored, LEARNED_SAVE_SECONDS)
            self._save_due = True

    def _stored(self) -> dict[str, Any]:
        self._save_due = False
        return learned.knowledge_to_json(self.knowledge)

    async def flush(self) -> None:
        """Writes what waits to be written, before the entry is unloaded; what comes later is dropped."""
        self._active = False
        if not self._save_due:
            return
        try:
            await self._store.async_save(self._stored())
        except Exception:
            _LOGGER.exception("What the rooms learned was not saved")


class Forecasts:
    """The rooms' preheat plans and the trace that checks the models of the profile. The plans reach the core as
    computed preheat starts only: nothing here commands a device, and whatever fails here is logged and stops nothing.
    Without a room that needs a plan nothing is fetched, without a model in the profile no trace is read, kept or
    written."""

    def __init__(self, hass: HomeAssistant, profile: Profile, learning: Learning) -> None:
        self._hass, self._profile, self._learning = hass, profile, learning
        self._checked = [name for name, room in profile.rooms.items() if room.model is not None]
        self._store: Store[dict[str, Any]] = Store(hass, FORECAST_VERSION, FORECAST_KEY)
        self._trace: dict[str, list[Point]] = {}
        self._loaded = False  # while False nothing is recorded: a save would overwrite the trace not read
        self._save_due = False
        self._fetched: Fetched | None = None  # the last good answer
        self._failing = False  # the last fetch failed
        self._plans: dict[str, dict[str, Any]] | None = None  # of the round that runs; None when they failed
        self.shown: dict[str, Any] = {}  # by room; empty after a round that made no plans

    async def load(self) -> None:
        if not self._checked:
            return
        try:
            stored = await self._store.async_load()
            if stored is not None:
                self._trace = trace_from_json(stored)
            self._loaded = True
        except Exception:
            _LOGGER.exception("The forecast's trace was not read; none is recorded until the integration is reloaded")

    async def run(self) -> None:
        """Fetches the hourly forecast again and again, until cancelled; apart from the rounds, which never wait."""
        while self._profile.forecast_rooms:
            await asyncio.sleep(FETCH_SECONDS if await self._fetch() else FETCH_RETRY_SECONDS)

    async def _fetch(self) -> bool:
        try:
            async with asyncio.timeout(CALL_SECONDS):
                answer = await self._hass.services.async_call(
                    "weather", "get_forecasts", {"entity_id": self._profile.weather.forecast, "type": "hourly"},
                    blocking=True, return_response=True)
            self._fetched = Fetched(dt_util.utcnow(), forecast_hours(self._profile, answer))
        except Exception:
            if not self._failing:  # once an outage, not every retry of it: the log keeps room for other faults
                _LOGGER.exception("The hourly forecast was not fetched; the last one stays until it is too old")
            self._failing = True
            return False
        self._failing = False
        return True

    def preheated(self, states: dict[str, Seen], snapshot: Snapshot, now: datetime.datetime) -> Snapshot:
        """Makes the plans of this round; the snapshot with their starts, or as it came when they fail."""
        self._plans = None
        self._learning.note(states, snapshot, self._fetched, now, self._place())
        try:
            weather = weather_ahead(self._profile, self._fetched, states, now)
            given = plans(self._profile, snapshot, weather, now, self._place())
            used, made = self._learning.preferred(snapshot, weather, given, now, self._place())
            snapshot = self._learning.with_waits(with_preheat(snapshot, used), made, now)
            self._plans = used
        except Exception:
            _LOGGER.exception("The round made no plans; the preheat begins at the start set in the profile")
        return snapshot

    def _place(self) -> Place:
        return Place(self._hass.config.latitude, self._hass.config.longitude)

    def record(self, states: dict[str, Seen], snapshot: Snapshot, decision: Decision, now: datetime.datetime) -> None:
        """Adds the round to the trace and shows its plans."""
        self.shown = {}
        try:
            if self._loaded:
                self._trace = {name: traced(self._trace.get(name, []), trace_point(
                    self._profile, states, snapshot, decision, name, dt_util.as_utc(now), self._fetched))
                    for name in self._checked}
                self._save_later()
            if self._plans is not None:
                self.shown = forecast_attributes(
                    self._profile, snapshot, self._plans, self._trace, now, self._place())
                for name in self.shown.keys() & self._learning.shown.keys():
                    self.shown[name]["learned"] = self._learning.shown[name]
        except Exception:
            _LOGGER.exception("The round was not recorded in the forecast")

    def trace_counts(self) -> dict[str, int]:
        """How many points the trace of each room has."""
        return {name: len(points) for name, points in self._trace.items()}

    def _save_later(self) -> None:
        """One write at a time is asked for: asking again before it is made would put it off, round after round."""
        if not self._save_due:
            self._store.async_delay_save(self._stored, TRACE_SAVE_SECONDS)
            self._save_due = True

    def _stored(self) -> dict[str, Any]:
        self._save_due = False
        return trace_to_json(self._trace)

    async def flush(self) -> None:
        """Writes what waits to be written, before the entry is unloaded."""
        if not self._save_due:
            return
        try:
            await self._store.async_save(self._stored())
        except Exception:
            _LOGGER.exception("The forecast's trace was not saved")


class Rounds:
    """Runs one round after another, each asked for by `ask`, and keeps the status of the last one."""

    def __init__(self, hass: HomeAssistant, profile: Profile, store: Store[dict[str, Any]], memory: Memory,
                 journal: Journal, forecasts: Forecasts, learning: Learning) -> None:
        self._hass, self.profile, self._store, self._memory = hass, profile, store, memory
        self.journal, self.forecasts, self.learning = journal, forecasts, learning
        self._own_switches = dict.fromkeys(profile.own_switches, False)  # each off until its entity says otherwise
        self._asked = asyncio.Event()
        self._listeners: list[Callable[[], None]] = []
        self.state: str | None = None  # None until the first round is over
        self.attributes: dict[str, Any] = {}
        if not profile.rules:
            self.state, self.attributes = STATE_NOT_CONFIGURED, failed_attributes(NOT_CONFIGURED_REASON)

    def on_status(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Calls `listener` after every round; returns the unsubscribe."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    @callback
    def ask(self, _trigger: Any = None) -> None:
        """Asks for a round; asked during a round, however often, one more follows it."""
        self._asked.set()

    @callback
    def switch(self, rule: str, on: bool) -> None:
        """Turns the integration's own switch of a rule and asks for a round that acts on it."""
        self._own_switches[rule] = on
        self.ask()

    def switched_on(self, rule: str) -> bool:
        """Whether the commands of the rule are executed: the user's entity tells it, where the profile names one."""
        entity = self.profile.switches.get(rule)
        return self._own_switches[rule] if entity is None else self._hass.states.is_state(entity, STATE_ON)

    async def run(self) -> None:
        """Rounds as they are asked for, until cancelled."""
        while True:
            await self._asked.wait()
            self._asked.clear()
            try:
                self.state, self.attributes = await self._round()
            except Exception as error:
                _LOGGER.exception("The round decided nothing")
                self.state = STATE_INCOMPLETE
                self.attributes = failed_attributes(f"{type(error).__name__}: {error}")
                self.forecasts.shown = {}  # the plans of an earlier round are not this one's
            self.attributes |= self.journal.attributes() | {"forecast": self.forecasts.shown}
            self._publish()

    async def _round(self) -> tuple[str, dict[str, Any]]:
        """One round; the state and the attributes of its status."""
        if not _celsius(self._hass):  # changed since the entry was set up
            raise Incomplete("the unit system of Home Assistant is not in °C")
        states = self._states()
        now = dt_util.now()  # one moment for the core and the plans: a plan that starts "now" has begun for the core
        snapshot = self.forecasts.preheated(states, build(self.profile, states, now.replace(tzinfo=None)), now)
        decision = decide(snapshot, self._memory)
        await self.journal.record(states, snapshot, decision)
        if decision.memory != self._memory:
            await self._store.async_save(memory_to_json(decision.memory))
            self._memory = decision.memory
        executed = [await self._handle(command) for command in decision.commands]
        self.forecasts.record(states, snapshot, decision, now)
        state = STATE_OK if any(self.switched_on(rule) for rule in self.profile.rules) else STATE_SHADOW
        if snapshot.settings.missing is not None:
            state = STATE_INCOMPLETE
        return state, round_attributes(snapshot, decision, executed)

    def _states(self) -> dict[str, Seen]:
        """The states of the profile's entities; one Home Assistant does not know is left out."""
        now = dt_util.utcnow()
        known = {entity: self._hass.states.get(entity) for entity in self.profile.entities}
        return {entity: Seen(state.state, state.attributes, (now - state.last_reported).total_seconds(),
                             (now - state.last_changed).total_seconds())
                for entity, state in known.items() if state is not None}

    async def _handle(self, command: Command) -> bool:
        """Executes the command when its rule is switched on; whether all its calls, made in order, succeeded."""
        if not self.switched_on(command.rule):
            return False
        for domain, service, data in service_calls(self.profile, (command,)):
            try:
                async with asyncio.timeout(CALL_SECONDS):
                    await self._hass.services.async_call(domain, service, data, blocking=True)
            except Exception:  # whatever the device's integration raises must not keep the other devices from theirs
                _LOGGER.exception("%s failed at %s.%s", command, domain, service)
                return False
        return True

    def _publish(self) -> None:
        for listener in tuple(self._listeners):
            try:
                listener()
            except Exception:  # a status that cannot be shown must not end the rounds
                _LOGGER.exception("The status was not published")


type HomeClimateConfigEntry = ConfigEntry[Rounds]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Registers the action; here and not with the entry, so that automations using it are always validated."""

    async def episodes(call: ServiceCall) -> ServiceResponse:
        entries: list[HomeClimateConfigEntry] = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_loaded")
        [entry] = entries  # the manifest allows one entry only
        # No schema library is imported: the one field is read here, so the shell depends on no validator.
        since = call.data.get(ATTR_SINCE)
        if since is not None:
            try:
                since = datetime.datetime.fromisoformat(str(since))
            except ValueError as error:
                raise ServiceValidationError(f"{ATTR_SINCE} is not a date and time: {since}") from error
        if since is not None and since.tzinfo is not None:
            since = since.astimezone(dt_util.now().tzinfo).replace(tzinfo=None)
        return entry.runtime_data.journal.response(since)

    hass.services.async_register(
        DOMAIN, SERVICE_EPISODES, episodes, supports_response=SupportsResponse.ONLY)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: HomeClimateConfigEntry) -> bool:
    if not _celsius(hass):
        raise ConfigEntryError(translation_domain=DOMAIN, translation_key="not_celsius")
    try:
        profile = parse_profile(entry.options.get(CONF_PROFILE))
    except ProfileError as error:  # never "not configured" instead: that would forget the entities of the house
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="bad_profile",
            translation_placeholders={"error": str(error)}) from error
    store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
    stored = await store.async_load()
    journal = Journal(hass, profile)
    await journal.load()
    learning = Learning(hass, entry, profile)
    await learning.load()
    forecasts = Forecasts(hass, profile, learning)
    await forecasts.load()
    memory = Memory() if stored is None else memory_from_json(stored)
    rounds = Rounds(hass, profile, store, memory, journal, forecasts, learning)
    entry.runtime_data = rounds
    _forget_entities(hass, entry, profile)
    # The switches have their restored states when this returns: the first round knows them.
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if not profile.rules:
        return True
    entry.async_on_unload(
        # On the clock, not from the start of the entry: a window that ends at 07:00 is acted on at 07:00.
        async_track_time_change(
            hass, rounds.ask, minute=range(0, MINUTES_AN_HOUR, ROUND_SECONDS // SECONDS_A_MINUTE), second=0))
    entry.async_on_unload(
        async_track_state_change_event(hass, [*profile.watched, *profile.switches.values()], rounds.ask))
    rounds.ask()
    # Tasks of the entry: Home Assistant cancels them when the entry unloads and when it stops.
    entry.async_create_background_task(hass, rounds.run(), f"{DOMAIN} rounds")
    entry.async_create_background_task(hass, forecasts.run(), f"{DOMAIN} forecast")
    return True


def _celsius(hass: HomeAssistant) -> bool:
    """Whether temperatures come in °C: Home Assistant converts them to its unit system, every number here is °C."""
    return hass.config.units.temperature_unit == UnitOfTemperature.CELSIUS


@callback
def _forget_entities(hass: HomeAssistant, entry: HomeClimateConfigEntry, profile: Profile) -> None:
    """Takes the entities this profile no longer makes out of the registry, where they would stay unavailable."""
    made = {STATUS_UNIQUE_ID,
            *(SWITCH_UNIQUE_ID.format(entry=entry.entry_id, rule=rule) for rule in profile.own_switches),
            *(SHOWN_UNIQUE_ID.format(room=room, value=value) for room in profile.shown_rooms for value in SHOWN_NAMES)}
    registry = er.async_get(hass)
    for known in er.async_entries_for_config_entry(registry, entry.entry_id):
        if known.unique_id not in made:
            registry.async_remove(known.entity_id)


async def async_unload_entry(hass: HomeAssistant, entry: HomeClimateConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.forecasts.flush()
        await entry.runtime_data.learning.flush()
    return unloaded
