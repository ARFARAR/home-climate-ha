"""The pure half of learning: what a round adds to the history of a room, when a lesson is due and what it leaves, the
plan of the learned model and whether it is the one used."""
import dataclasses
import datetime
import itertools
import math
import statistics
import types
from collections.abc import Callable, Mapping
from typing import Any

from . import inertia
from .climate import Mode, Snapshot
from .forecast import Hour, NoForecast, Place, Point, backtest
from .forecast.sun import facade_irradiance, position, utc
from .inertia.fit import AHEAD_HOURS
from .inertia.filter import held as filled
from .inertia.history import EPOCH, STEP
from .inertia.lesson import EXAM_STEPS
from .inertia.model import DAY_STEPS, HOUR_STEPS, LIMITS
from .profile import CONTROL, Profile, RoomProfile
from .snapshot import (
    NO_FORECAST, Fetched, Seen, acting, held, hour_at, next_day_start, no_target, plan_made, plan_skipped, rounded,
    trusted_air,
)

FIRST_LESSON_STEPS = 6 * DAY_STEPS  # the two of the exam, the three `inertia` asks for, and one for gaps and windows
NEXT_LESSON = datetime.timedelta(days=2)  # the length of the exam: the model in use has not seen its days
NEXT_TRY = datetime.timedelta(days=1)  # after a lesson that came to nothing: what was missing needs time to collect
LESSON_LASTS = datetime.timedelta(days=7)  # three lessons missed: nobody knows any more how good the model is
WATER_STEPS = 6 * HOUR_STEPS  # of heating: about one preheat, so that the cold water of its beginning weighs little
FOLLOWED_STEPS = 2 * DAY_STEPS  # the filter has found the walls long before; more would only cost each round time
LATE_STEPS = 1  # so old the newest row may be: the air hardly moves in one step
PUT_OFF_MINUTES = 30  # a begun preheat is put off for no less: two plans in a row differ by a quarter of an hour
DAYS_DIGITS = 1  # of the days of history shown
MODEL_DIGITS = 3  # significant ones of the numbers shown: a lesson does not know them better


@dataclasses.dataclass(frozen=True)
class Knowledge:
    """What a room recorded, and what its last lesson left."""

    history: inertia.History = inertia.History()
    model: inertia.RoomModel | None = None  # None until the first lesson succeeds
    usable: bool = False  # whether the start of a preheat may depend on the model
    error: float | None = None  # °C, the model's mean error 6 h ahead in its exam; None when it had none
    rival: float | None = None  # °C, that of the user's model on the same days; None without one
    learned_at: datetime.datetime | None = None  # the last lesson that was completed
    tried_at: datetime.datetime | None = None  # the last lesson, completed or not
    reason: str | None = None  # why the last lesson came to nothing or no longer counts; None when it does
    about: tuple[str, str, str] | None = None  # what all this is true for, see `_about`; None before the first round


NOTHING = Knowledge()  # of a room that has just begun


def noted(profile: Profile, states: Mapping[str, Seen], snapshot: Snapshot, name: str, at: datetime.datetime,
          fetched: Fetched | None, knowledge: Knowledge) -> Knowledge:
    """The knowledge of a room with the row of this round. A unit that does not heat outside the heating season is not
    one that rests, so nothing is said of it then."""
    knowledge = _still_true(knowledge, _about(profile.rooms[name]), at)
    heating, outdoor, cloud, water = acting(profile, states, name, at, fetched)
    return dataclasses.replace(knowledge, history=knowledge.history.with_row(
        at, trusted_air(snapshot, snapshot.rooms[name]), heating if snapshot.mode is Mode.HEATING else None, outdoor,
        cloud, water))


def _about(room):
    """What a history and a model belong to: the unit and the air sensor, the water sensor, the facades."""
    return f"{room.unit} {room.air}", str(room.water), str(room.facades)


def _still_true(knowledge, about, now):
    """The knowledge without what another device recorded, without a model learned on other drives, and with one whose
    lesson is too old no longer usable."""
    if knowledge.about is not None and knowledge.about != about:
        (devices, water, _sun), rows = knowledge.about, knowledge.history.rows
        if devices != about[0]:
            rows = ()
        elif water != about[1]:
            rows = tuple((*row[:-1], None) for row in rows)
        knowledge = Knowledge(history=inertia.History(rows))
    knowledge = dataclasses.replace(knowledge, about=about)
    if knowledge.usable and knowledge.learned_at is not None and utc(now) - utc(knowledge.learned_at) > LESSON_LASTS:
        days = (utc(now) - utc(knowledge.learned_at)).days
        return dataclasses.replace(knowledge, usable=False, reason=f"the last lesson was {days} days ago")
    return knowledge


def due(knowledge: Knowledge, now: datetime.datetime) -> bool:
    """Whether it is time for a lesson. A lesson from the future was given before the clock was set back."""
    if len(knowledge.history.rows) < FIRST_LESSON_STEPS:
        return False
    if knowledge.tried_at is None:
        return True
    passed = utc(now) - utc(knowledge.tried_at)
    return passed < datetime.timedelta() or passed >= (NEXT_LESSON if knowledge.reason is None else NEXT_TRY)


def taught(knowledge: Knowledge, room: RoomProfile, place: Place, now: datetime.datetime) -> Knowledge:
    """The knowledge after a lesson on the whole history. It takes seconds: not for a round to wait for."""
    rows = knowledge.history.rows
    if room.water is not None and all(row[-1] is None for row in rows):
        # Learned without the water, the model would be wrong as soon as there is some.
        return failed(knowledge, "no water recorded yet", now)
    moments = _moments(rows, room, place)
    rival = _rival_error(rows, moments, room, place)
    done = inertia.lesson(moments, knowledge.model, rival)
    if done.reason is not None:
        return failed(knowledge, done.reason, now)
    beaten = room.model is None or rival is not None  # a user's model nobody could examine is not known to be worse
    return dataclasses.replace(knowledge, model=done.model, usable=done.usable and beaten, error=done.error,
                               rival=rival, learned_at=now, tried_at=now, reason=None)


def failed(knowledge: Knowledge, reason: str, now: datetime.datetime) -> Knowledge:
    """The knowledge after a lesson that came to nothing: the model stays, but nobody has examined it."""
    return dataclasses.replace(knowledge, usable=False, error=None, rival=None, tried_at=now, reason=reason)


def _rival_error(rows, moments, room, place):
    """The error of the user's model on the days of the exam, None without one or when it could not be examined. The
    same is asked of it as of the learned one: the air of an open window is left out, a short gap of a drive holds its
    last value."""
    if room.model is None or not rows:
        return None
    first, last, opened = rows[0][0], rows[-1][0], inertia.open_window(moments)
    dry = inertia.History(tuple((*row[:-1], None) for row in rows))
    drives = filled(dry.moments(lambda _at, cloud: cloud if room.model.sun else 0.0))  # the clouds in the sun's place
    points = []
    for index in range(max(0, last - EXAM_STEPS + 1 - first), last - first + 1):
        heating, outdoor, cloud, _water = drives[index] or (None, None, None, None)
        points.append(Point(EPOCH + (first + index) * STEP, None if opened[index] else moments[index].room,
                            None if heating is None else bool(heating), outdoor, cloud))
    return backtest(room.model, points, place, room.facades, [AHEAD_HOURS])[AHEAD_HOURS].mean_abs


def learned_plans(profile: Profile, snapshot: Snapshot, knowledge: Mapping[str, Knowledge], weather: list[Hour],
                  now: datetime.datetime, place: Place) -> dict[str, dict[str, Any]]:
    """The preheat plan by the learned model of every room that learns, or why it has none, in the form of
    `snapshot.plans`. `now` has its zone; the round of this moment is already noted. Without a day start there are
    none."""
    if snapshot.settings.missing is not None:
        return {}
    ready_at = next_day_start(now, snapshot.settings.day_start)
    return {name: _plan(snapshot, snapshot.rooms[name], described, knowledge.get(name, NOTHING), weather, now, ready_at,
                        place)
            for name, described in profile.learning_rooms.items()}


def _plan(snapshot, room, described, known, weather, now, ready_at, place):
    """The plan of one room, or why there is none."""
    skipped = no_target(snapshot, room)
    if skipped is not None:
        return plan_skipped(skipped)
    if known.model is None:
        return plan_skipped("nothing learned yet")
    if trusted_air(snapshot, room) is None:  # the filter would go on for two days without a reading
        return plan_skipped("no air reading")
    rows = _followed(known)
    moments = _moments(rows, described, place)
    watered = any(moment.water is not None for moment in moments)
    state = None
    if rows and (utc(now) - EPOCH) // STEP - rows[-1][0] <= LATE_STEPS and (described.water is not None) == watered:
        state = inertia.follow(known.model, moments)
    if state is None:
        return plan_skipped("no history")
    water = _water_ahead(known.history.rows) if watered else None
    if watered and water is None:
        return plan_skipped("no water while heating")
    if not weather:
        return plan_skipped(NO_FORECAST)
    begins = [utc(now) + step * STEP for step in range(math.ceil((utc(ready_at) - utc(now)) / STEP))]
    try:
        drives = _drives(begins, weather, water, described, place)
    except NoForecast as error:
        return plan_skipped(f"{NO_FORECAST}: {error}")
    hold = held(room, snapshot.settings, now)
    setpoints = [[kept.setpoint for kept in hold if kept.at <= begin][-1] for begin in begins]
    return plan_made(inertia.plan(known.model, state, now, ready_at, room.heat_day, drives, setpoints))


def _water_ahead(rows):
    """The water of the last hours in which the unit heated, None when it never did. That of a unit at rest cools to
    the room; held for the hours ahead it would call the unit too weak and start it, again and again."""
    heated = (row[-1] for row in reversed(rows) if row[2] and row[-1] is not None)
    newest = [*itertools.islice(heated, WATER_STEPS)]
    return statistics.median(newest) if newest else None


def _drives(begins, weather, water, described, place):
    """What acts in each step ahead: the weather of the forecast's hour that covers its begin, this water."""
    irradiance, drives = _irradiance(described, place), []
    for begin in begins:
        hour = hour_at(weather, begin)
        if hour is None:
            raise NoForecast(f"no weather for {begin.isoformat()}")
        sun = irradiance(begin + STEP / 2, hour.cloud)
        if sun is None:
            raise NoForecast(f"no cloud cover for {begin.isoformat()}")
        drives.append(inertia.Moment(room=None, heating=None, outdoor=hour.outdoor, sun=sun, water=water))
    return drives


def _followed(knowledge):
    """The newest rows, those a round looks at."""
    rows = knowledge.history.rows
    return tuple(row for row in rows if row[0] > rows[-1][0] - FOLLOWED_STEPS)


def _moments(rows, room, place):
    """The rows as the model takes them. The water counts only while the profile names its sensor: the rows of one that
    was taken out would make a gap of all that came after."""
    if room.water is None:
        rows = tuple((*row[:-1], None) for row in rows)
    return inertia.History(rows).moments(_irradiance(room, place))


def _irradiance(room, place) -> Callable[[datetime.datetime, float | None], float | None]:
    """W/m² on the room's facades by the moment and its clouds: 0 without facades, None when the clouds are not known
    and the sun is up."""

    def irradiance(at, cloud):
        if not room.facades:
            return 0.0
        elevation, azimuth = position(at, place)
        parts = [facade_irradiance(elevation, azimuth, cloud, facade.azimuth) for facade in room.facades]
        return None if None in parts else sum(
            facade.share * part for facade, part in zip(room.facades, parts, strict=True))

    return irradiance


def _used(profile, knowledge, learned) -> dict[str, dict[str, Any]]:
    """The learned plans that stand in the place of the others: of a room that may be controlled by them, made by a
    model that passed its exam."""
    return {name: learned[name] for name, room in profile.learning_rooms.items()
            if room.learning == CONTROL and knowledge.get(name, NOTHING).usable
            and name in learned and learned[name]["skipped"] is None}


def chosen(profile: Profile, knowledge: Mapping[str, Knowledge], given: Mapping[str, dict[str, Any]],
           learned: Mapping[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The plan each room is preheated by: the learned one where it is used, else that of the user's model."""
    return {**given, **_used(profile, knowledge, learned)}


def with_waits(snapshot: Snapshot, profile: Profile, knowledge: Mapping[str, Knowledge],
               learned: Mapping[str, dict[str, Any]], now: datetime.datetime) -> Snapshot:
    """The snapshot with a begun preheat put off in each room whose used plan has time to spare."""
    rooms = dict(snapshot.rooms)
    for name, made in _used(profile, knowledge, learned).items():
        if not made["needed"] or (datetime.datetime.fromisoformat(made["start"]) - utc(now)
                                  >= datetime.timedelta(minutes=PUT_OFF_MINUTES)):
            rooms[name] = dataclasses.replace(rooms[name], preheat_waits=True)
    return dataclasses.replace(snapshot, rooms=types.MappingProxyType(rooms))


def learned_attributes(profile: Profile, knowledge: Mapping[str, Knowledge],
                       learned: Mapping[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """What the status shows of every room that learns, plain JSON types; `learned` are the plans of the round."""
    used, shown = _used(profile, knowledge, learned), {}
    for name in profile.learning_rooms:
        known = knowledge.get(name, NOTHING)
        opened = inertia.open_window(inertia.History(_followed(known)).moments(lambda _at, _cloud: None))
        shown[name] = {
            "days": round(len(known.history.rows) / DAY_STEPS, DAYS_DIGITS), "state": _state(known),
            "reason": known.reason, "error": rounded(known.error), "rival": rounded(known.rival),
            "learned_at": _text(known.learned_at), "plan": learned.get(name),
            "window_open": bool(opened) and opened[-1], "used": name in used,
            "model": None if known.model is None else {
                field: float(f"{value:.{MODEL_DIGITS}g}") for field, value in dataclasses.asdict(known.model).items()}}
    return shown


def _state(knowledge):
    if knowledge.model is None:
        return "collecting"
    return "learned" if knowledge.usable else "not usable"


def lessons_told(knowledge: Mapping[str, Knowledge]) -> dict[str, dict[str, Any]]:
    """How much each room has recorded and how its last lesson ended, plain JSON types."""
    return {name: {"rows": len(known.history.rows), **_outcome(known)} for name, known in knowledge.items()}


def _outcome(knowledge):
    return {"usable": knowledge.usable, "error": knowledge.error, "rival": knowledge.rival, "reason": knowledge.reason,
            "learned_at": _text(knowledge.learned_at), "tried_at": _text(knowledge.tried_at)}


def knowledge_to_json(knowledge: Mapping[str, Knowledge]) -> dict[str, Any]:
    """The knowledge of every room as plain JSON types."""
    return {name: {"history": known.history.to_json(),
                   "model": None if known.model is None else dataclasses.asdict(known.model),
                   "about": known.about, **_outcome(known)}
            for name, known in knowledge.items()}


def knowledge_from_json(stored: Mapping[str, Any]) -> dict[str, Knowledge]:
    """The knowledge `knowledge_to_json` made this of; anything else raises."""
    return {name: Knowledge(
        history=inertia.History.from_json(known["history"]),
        model=None if known["model"] is None else _possible(inertia.RoomModel(**known["model"])),
        about=None if known["about"] is None else tuple(known["about"]), usable=known["usable"],
        error=known["error"], rival=known["rival"], reason=known["reason"], learned_at=_moment(known["learned_at"]),
        tried_at=_moment(known["tried_at"])) for name, known in stored.items()}


def _possible(model):
    """The model, when every number of it is one of a room."""
    for field, (low, high) in LIMITS.items():
        if not low <= getattr(model, field) <= high:
            raise ValueError(f"{field} of a stored model is {getattr(model, field)}")
    return model


def _text(moment):
    return None if moment is None else moment.isoformat()


def _moment(text):
    return None if text is None else datetime.datetime.fromisoformat(text)
