"""The pure half of the shell: Home Assistant states in, a snapshot and a sample for the journal out; decisions in,
service calls and plain JSON out."""
import dataclasses
import datetime
import math
import types
from collections.abc import Mapping
from typing import Any

from .climate import (
    Alert, ClearAlert, Floor, FloorMemory, FloorSettings, FloorUnit, Memory, Mode, Rail, RailSettings, Reading, Room,
    RoomMemory, SetFloor, SetRail, SetRoomSetpoint, Settings, SetWaterOffset, Snapshot, Unit, Water, WaterMemory,
    WaterSettings, WaterWindow, inside,
)
from .const import BACKTEST_HORIZONS, FORECAST_MAX_AGE_HOURS, TRACE_HOURS
from .episodes import Sample, Subject
from .forecast import HOUR, Held, Hour, NoForecast, Place, Plan, Point, backtest, plan
from .profile import (
    CLOUD_RANGE, FLOOR_RANGE, HUMIDITY_RANGE, MARGIN_MINUTES_RANGE, PRECOOL_BOOST_RANGE, PREHEAT_BOOST_RANGE,
    RAIL_RANGE, ROOM_RANGE, WATER_RANGE, Entity, Profile,
)

UNREACHABLE = frozenset({"unavailable", "unknown"})  # states of an entity whose device does not answer
HEATS, COOLS = "heat", "cool"  # the states of a climate entity that heats and of one that cools
ON = "on"  # the state of a switch that is on
RUNS = frozenset({HEATS, COOLS})  # the states of a room's unit that works towards the target
MODES = types.MappingProxyType({  # what an entity may show of the mode: a select or a sensor, a climate entity
    "heating": Mode.HEATING, "cooling": Mode.COOLING, HEATS: Mode.HEATING, COOLS: Mode.COOLING})
HEATING_ACTION = "heating"  # the `hvac_action` of a unit that delivers heat at this moment
SHOWN_DIGITS = 2  # of the forecast's degrees; air sensors report no finer
NO_FORECAST = "no forecast"  # why a plan was not made: nothing usable was fetched, or, with what is missing, too little
MIDNIGHT = datetime.time()
NO_SCHEDULE = types.MappingProxyType({  # of a house without rooms, or whose schedule is missing: no rule reads it
    "night_start": MIDNIGHT, "day_start": MIDNIGHT, "preheat_start": MIDNIGHT, "precool_start": MIDNIGHT,
    "preheat_boost": 0, "precool_boost": 0})


@dataclasses.dataclass(frozen=True)
class Seen:
    """A Home Assistant state."""

    state: str
    attributes: Mapping[str, Any]
    age: float  # seconds since it was last reported
    changed: float | None = None  # seconds since the state last changed


class Incomplete(Exception):
    """Something is missing without which nothing can be decided, or no room."""


def build(profile: Profile, states: Mapping[str, Seen], now: datetime.datetime) -> Snapshot:
    """The core's snapshot of these states; `now` is the local wall clock without a zone."""
    rooms = {
        name: Room(
            heat_day=_degrees(states, room.heat_day, ROOM_RANGE),
            heat_night=_degrees(states, room.heat_night, ROOM_RANGE),
            cool=_degrees(states, room.cool, ROOM_RANGE), preheat=room.preheat, air=_reading(states, room.air),
            panel=_value(states, room.panel), unit=_unit(states, room.unit))
        for name, room in profile.rooms.items()}
    floors = {} if profile.floors is None else {
        name: _floor(states, floor) for name, floor in profile.floors.floors.items()}
    return Snapshot(
        now, _mode(states, profile.mode), _settings(profile, states), types.MappingProxyType(rooms),
        types.MappingProxyType(floors), None if profile.water is None else _water(states, profile.water),
        None if profile.rail is None else _rail(states, profile.rail))


def _settings(profile, states) -> Settings:
    """The settings of every rule; those of a rule the profile does not describe are None."""
    floors, water, rail = profile.floors, profile.water, profile.rail
    try:
        schedule = _schedule(profile, states)
    except Incomplete as error:  # the other rules go on: they have to switch off in time what is on
        schedule = {**NO_SCHEDULE, "missing": str(error)}
    return Settings(
        **schedule,
        floors=None if floors is None else _group(
            FloorSettings, cheap_start=_clock(states, floors.cheap_start), cheap_end=_clock(states, floors.cheap_end),
            margin_minutes=_value(states, floors.margin_minutes, MARGIN_MINUTES_RANGE)),
        water=None if water is None else _group(
            WaterSettings, heating=_window(states, water.heating), cooling=_window(states, water.cooling)),
        rail=None if rail is None else _group(
            RailSettings, low=_value(states, rail.low, RAIL_RANGE), high=_value(states, rail.high, RAIL_RANGE),
            margin=_value(states, rail.margin, HUMIDITY_RANGE),
            margin_warm=_value(states, rail.margin_warm, HUMIDITY_RANGE),
            fallback=_value(states, rail.fallback, HUMIDITY_RANGE)))


def _schedule(profile, states) -> dict[str, Any]:
    """The schedule of the rooms; without rooms nothing of it can be missing."""
    if not profile.rooms:
        return NO_SCHEDULE
    schedule = profile.schedule
    return {"night_start": _time(states, schedule.night_start), "day_start": _time(states, schedule.day_start),
            "preheat_start": _time(states, schedule.preheat_start),
            "precool_start": _time(states, schedule.precool_start),
            "preheat_boost": _boost(states, schedule.preheat_boost, PREHEAT_BOOST_RANGE),
            "precool_boost": _boost(states, schedule.precool_boost, PRECOOL_BOOST_RANGE)}


def sample(profile: Profile, states: Mapping[str, Seen], snapshot: Snapshot, decision) -> Sample:
    """What the journal of episodes is told about this round."""
    subjects, actions = {}, {}
    for name, room in snapshot.rooms.items():
        if snapshot.mode is None or room.unit is None or snapshot.settings.missing is not None:
            continue
        report = decision.report[name]
        subjects[name] = Subject(
            value=_room_value(profile.rooms[name], room, report), target=report.target,
            on=states[profile.rooms[name].unit].state in RUNS, heating=snapshot.mode is Mode.HEATING)
        actions[name] = {"setpoint": room.unit.setpoint, "wanted": report.setpoint, "panel": room.panel,
                         "call": report.call, "by_air": report.by_air}
    for name, floor in ({} if profile.floors is None else profile.floors.floors).items():
        seen = states.get(floor.unit)
        if seen is None or seen.state in UNREACHABLE:
            continue
        target = _number(seen.attributes.get("temperature"))
        subjects[name] = Subject(value=_number(seen.attributes.get("current_temperature")), target=target,
                                 on=seen.state == HEATS, heating=True)
        actions[name] = {"setpoint": target}
    conditions = {name: _value(states, entity) for name, entity in profile.conditions.items()}
    return Sample(snapshot.now, subjects, conditions, actions)


def _room_value(described, room, report):
    """What the room's episodes follow: the air where the room has an air sensor, else the wall panel. A room
    whose air sensor is not trusted in this round has no value (a gap), never the panel's: one episode, one source."""
    if described.air is None:
        return room.panel
    return room.air.value if report.by_air else None


def ended_since(finished: list[dict[str, Any]], since: datetime.datetime | None) -> list[dict[str, Any]]:
    """The finished episodes, in JSON form, that ended at or after `since` (local, without a zone); None: all."""
    return [episode for episode in finished
            if since is None or datetime.datetime.fromisoformat(episode["ended"]) >= since]


def service_calls(profile: Profile, commands) -> list[tuple[str, str, dict[str, Any]]]:
    """The Home Assistant calls (domain, service, data) of the commands, in their order; a command may need several."""
    return [call for command in commands for call in _calls(profile, command)]


def _calls(profile, command):
    """The calls of one command, in the order they have to be made."""
    match command:
        case SetRoomSetpoint(room=room, degrees=degrees):
            return [("climate", "set_temperature", {"entity_id": profile.rooms[room].unit, "temperature": degrees})]
        case SetFloor(floor=floor, on=True, degrees=degrees):
            unit = {"entity_id": profile.floors.floors[floor].unit}
            return [("climate", "turn_on", unit), ("climate", "set_temperature", {**unit, "temperature": degrees})]
        case SetFloor(floor=floor):
            return [("climate", "turn_off", {"entity_id": profile.floors.floors[floor].unit})]
        case SetWaterOffset(value=value):
            return [("number", "set_value", {"entity_id": profile.water.offset, "value": value})]
        case SetRail(on=on):
            return [("switch", "turn_on" if on else "turn_off", {"entity_id": profile.rail.plug})]
        case Alert(key=key, title=title, message=message):
            text = {"title": title, "message": message}
            pushed = [] if profile.notify is None else [(*profile.notify.split("."), text)]
            return [("persistent_notification", "create", {"notification_id": key, **text}), *pushed]
        case ClearAlert(key=key):
            return [("persistent_notification", "dismiss", {"notification_id": key})]
    raise TypeError(f"no service call for {command!r}")


def memory_to_json(memory: Memory) -> dict[str, Any]:
    """The core's memory as plain JSON types."""
    return {"rooms": {name: _plain(room) for name, room in memory.rooms.items()},
            "floors": {name: _plain(floor) for name, floor in memory.floors.items()},
            "water": _plain(memory.water)}


def memory_from_json(stored: Mapping[str, Any]) -> Memory:
    """The memory `memory_to_json` made this of; a file older than the floors and the water holds the rooms only, one
    older than the end of a preheat has none."""
    return Memory(
        rooms=types.MappingProxyType({
            name: RoomMemory(**_with_times({"preheat_until": None, **room}, "since", "preheat_until"))
            for name, room in stored["rooms"].items()}),
        floors=types.MappingProxyType({
            name: FloorMemory(**_with_times(floor, "started", "peak_at"))
            for name, floor in stored.get("floors", {}).items()}),
        water=WaterMemory(**stored.get("water", {})))


def _plain(record) -> dict[str, Any]:
    """The fields of a flat dataclass as plain JSON types, its times as text."""
    return {field: value.isoformat() if isinstance(value, datetime.datetime) else value
            for field, value in dataclasses.asdict(record).items()}


def _with_times(stored, *fields) -> dict[str, Any]:
    """The stored fields with these read back from text as times."""
    return {**stored, **{field: None if stored[field] is None else datetime.datetime.fromisoformat(stored[field])
                         for field in fields}}


def round_attributes(snapshot, decision, executed) -> dict[str, Any]:
    """The status attributes of a round, plain JSON types; `executed` tells it for each command, in their order."""
    rooms = {}
    for name, report in decision.report.items():
        unit = snapshot.rooms[name].unit
        rooms[name] = {**dataclasses.asdict(report), "unit": None if unit is None else dataclasses.asdict(unit)}
    commands = [{**dataclasses.asdict(command), "executed": done}
                for command, done in zip(decision.commands, executed, strict=True)]
    return {"reason": snapshot.settings.missing, "rooms": rooms,
            "floors": {name: _plain(report) for name, report in decision.floors.items()},
            "water": None if decision.water is None else _plain(decision.water),
            "rail": None if decision.rail is None else _plain(decision.rail), "commands": commands}


def failed_attributes(reason: str) -> dict[str, Any]:
    """The status attributes of a round that decided nothing."""
    return {"reason": reason, "rooms": {}, "floors": {}, "water": None, "rail": None, "commands": []}


def room_shown(attributes: Mapping[str, Any], name: str) -> dict[str, Any]:
    """What the dashboard shows of a room, from the status attributes (empty before the first round): its target, its
    call and how far the setpoint wanted for the unit is from the target. What the round did not make is None."""
    room = attributes.get("rooms", {}).get(name)
    if room is None:
        return {"target": None, "call": None, "correction": None}
    target, setpoint = room["target"], room["setpoint"]
    return {"target": target, "call": room["call"],
            "correction": None if target is None or setpoint is None else setpoint - target}


@dataclasses.dataclass(frozen=True)
class Fetched:
    """An hourly forecast and when it was fetched."""

    at: datetime.datetime
    hours: list[Hour]


def forecast_hours(profile: Profile, answer: Mapping[str, Any]) -> list[Hour]:
    """The hours of a `weather.get_forecasts` answer, in order; one without a time, its zone or a temperature is
    left out."""
    hours = []
    for entry in answer[profile.weather.forecast]["forecast"]:
        at, outdoor = _moment(entry.get("datetime")), _number(entry.get("temperature"))
        if at is not None and outdoor is not None:
            hours.append(Hour(at, outdoor, _within(_number(entry.get("cloud_coverage")), CLOUD_RANGE)))
    return sorted(hours, key=lambda hour: hour.at)


def weather_ahead(profile: Profile, fetched: Fetched | None, states: Mapping[str, Seen],
                  now: datetime.datetime) -> list[Hour]:
    """The hours the plans may use; empty when nothing was fetched or it is too old. A forecast that begins with the
    next hour is completed by the weather of this moment."""
    if fetched is None or now - fetched.at > datetime.timedelta(hours=FORECAST_MAX_AGE_HOURS) or not fetched.hours:
        return []
    first = fetched.hours[0].at
    outdoor = _value(states, profile.weather.outdoor)
    if first - HOUR <= now < first and outdoor is not None:
        return [Hour(first - HOUR, outdoor, _value(states, profile.weather.cloud, CLOUD_RANGE)), *fetched.hours]
    return fetched.hours


def trace_point(profile: Profile, states: Mapping[str, Seen], snapshot: Snapshot, decision, name: str,
                at: datetime.datetime, fetched: Fetched | None) -> Point:
    """What this round adds to the trace of a room."""
    heating, outdoor, cloud, _water = acting(profile, states, name, at, fetched)
    return Point(
        at=at, room=_room_value(profile.rooms[name], snapshot.rooms[name], decision.report[name]),
        heating=heating, outdoor=outdoor, cloud=cloud)


def acting(profile: Profile, states: Mapping[str, Seen], name: str, at: datetime.datetime,
           fetched: Fetched | None) -> tuple[bool | None, float | None, float | None, float | None]:
    """What acts on a room at this moment: whether its unit heats, the outdoor air, the clouds, the water in the unit;
    None for what is not known. The outdoor air or the clouds the weather entities do not show (they go with the
    internet) are those of the forecast's hour that covers `at`, while the forecast counts."""
    action = _attribute(states, profile.rooms[name].unit, "hvac_action")
    outdoor, cloud = _value(states, profile.weather.outdoor), _value(states, profile.weather.cloud, CLOUD_RANGE)
    hour = hour_at(weather_ahead(profile, fetched, states, at), at)
    if hour is not None:
        outdoor, cloud = hour.outdoor if outdoor is None else outdoor, hour.cloud if cloud is None else cloud
    return (None if action is None else action == HEATING_ACTION, outdoor, cloud,
            _value(states, profile.rooms[name].water))


def hour_at(weather: list[Hour], at: datetime.datetime) -> Hour | None:
    """The hour that covers this moment, None without one."""
    return next((hour for hour in weather if hour.at <= at < hour.at + HOUR), None)


def traced(points: list[Point], point: Point) -> list[Point]:
    """The trace with this point at its end, without what is older than it is kept for. Points after the new one are
    from before the clock was set back; they go too, the trace stays ordered."""
    oldest = point.at - datetime.timedelta(hours=TRACE_HOURS)
    return [*(kept for kept in points if oldest <= kept.at < point.at), point]


def trace_to_json(trace: Mapping[str, list[Point]]) -> dict[str, Any]:
    """The trace of every room as plain JSON types."""
    return {name: [_plain(point) for point in points] for name, points in trace.items()}


def trace_from_json(stored: Mapping[str, Any]) -> dict[str, list[Point]]:
    """The trace `trace_to_json` made this of."""
    return {name: [Point(**_with_times(point, "at")) for point in points] for name, points in stored.items()}


def next_day_start(now: datetime.datetime, day_start: datetime.time) -> datetime.datetime:
    """The next time the clock of `now`'s zone shows `day_start`, never `now` itself."""
    today = datetime.datetime.combine(now.date(), day_start, tzinfo=now.tzinfo)
    if today.timestamp() > now.timestamp():  # moments, not clock faces: on the night of a clock change they differ
        return today
    return datetime.datetime.combine(now.date() + datetime.timedelta(days=1), day_start, tzinfo=now.tzinfo)


def plans(profile: Profile, snapshot: Snapshot, weather: list[Hour], now: datetime.datetime,
          place: Place) -> dict[str, dict[str, Any]]:
    """The preheat plan of every room of the forecast, or why it has none, plain JSON types; `now` is the snapshot's
    moment with its zone. Without a day start there are none."""
    if snapshot.settings.missing is not None:
        return {}
    ready_at = next_day_start(now, snapshot.settings.day_start)
    return {name: _plan_shown(snapshot, snapshot.rooms[name], described, weather, now, ready_at, place)
            for name, described in profile.forecast_rooms.items()}


def with_preheat(snapshot: Snapshot, plans: Mapping[str, Mapping[str, Any]]) -> Snapshot:
    """The snapshot with the start of each plan that needs heating as its room's computed preheat start."""
    rooms = dict(snapshot.rooms)
    for name, made in plans.items():
        if made["needed"] and made["start"] is not None:
            start = datetime.datetime.fromisoformat(made["start"]).time()  # its offset is the local one
            rooms[name] = dataclasses.replace(rooms[name], preheat_start=start)
    return dataclasses.replace(snapshot, rooms=types.MappingProxyType(rooms))


def forecast_attributes(profile: Profile, snapshot: Snapshot, plans: Mapping[str, Mapping[str, Any]],
                        trace: Mapping[str, list[Point]], now: datetime.datetime, place: Place) -> dict[str, Any]:
    """These plans and the model's error of every room of the forecast, plain JSON types; `now` is the local time
    with its zone the plans were made at."""
    ready_at = next_day_start(now, snapshot.settings.day_start)
    shown = {}
    for name, described in profile.forecast_rooms.items():
        if name not in plans:  # the schedule is missing
            continue
        errors = {} if described.model is None else backtest(
            described.model, trace.get(name, []), place, described.facades, BACKTEST_HORIZONS)
        shown[name] = {
            "target": snapshot.rooms[name].heat_day, "ready_at": ready_at.isoformat(),
            **plans[name],
            "errors": {f"{horizon:g}": {"mean_abs": rounded(error.mean_abs), "bias": rounded(error.bias),
                                        "count": error.count} for horizon, error in errors.items()}}
    return shown


def trusted_air(snapshot: Snapshot, room: Room) -> float | None:
    """The room's air when the core would regulate by it (`by_air` of its rooms rule), else None."""
    trusted = room.air is not None and room.air.age <= snapshot.settings.tuning.stale and room.panel is not None
    return room.air.value if trusted else None


def _plan_shown(snapshot, room, described, weather, now, ready_at, place):
    """The plan of one room, or why there is none."""
    value = trusted_air(snapshot, room)
    skipped = no_target(snapshot, room)
    if skipped is not None:
        return plan_skipped(skipped)
    if described.model is None:
        return plan_skipped("no model")
    if value is None:
        return plan_skipped("no air reading")
    if not weather:
        return plan_skipped(NO_FORECAST)
    try:
        return plan_made(plan(described.model, value, now, ready_at, room.heat_day, weather, place, described.facades,
                              hold=held(room, snapshot.settings, now)))
    except NoForecast as error:
        return plan_skipped(f"{NO_FORECAST}: {error}")


def no_target(snapshot: Snapshot, room: Room) -> str | None:
    """Why the room has nothing to be preheated to, or to be held at until then; None when it has."""
    if snapshot.mode is not Mode.HEATING:
        return "mode is not heating"
    if room.heat_day is None:
        return "no day target"
    return "no night target" if room.heat_night is None else None


def plan_made(made: Plan) -> dict[str, Any]:
    """A plan as plain JSON types."""
    return {"free": rounded(made.free), "needed": made.needed,
            "start": None if made.start is None else made.start.isoformat(), "reachable": made.reachable,
            "skipped": None}


def plan_skipped(reason: str) -> dict[str, Any]:
    """What stands in the place of a plan that could not be made."""
    return {"free": None, "needed": None, "start": None, "reachable": None, "skipped": reason}


def held(room: Room, settings: Settings, now: datetime.datetime) -> list[Held]:
    """The setpoints that hold the room from now on: the day one until the night starts, then the night one."""
    if inside(settings.night_start, settings.day_start, now.time()):
        return [Held(now, room.heat_night)]
    return [Held(now, room.heat_day), Held(next_day_start(now, settings.night_start), room.heat_night)]


def rounded(degrees: float | None) -> float | None:
    """The degrees as they are shown."""
    return None if degrees is None else round(degrees, SHOWN_DIGITS)


def _moment(text) -> datetime.datetime | None:
    """The time with its zone the text shows, None when it is none or has no zone."""
    try:
        moment = datetime.datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    return None if moment.utcoffset() is None else moment


def _number(value) -> float | None:
    """The value as a finite number, None when it is not one."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _held_by(states, setting) -> Any:
    """What a setting of the profile is now: a literal is itself, an entity what it shows; None when it is missing."""
    if not isinstance(setting, Entity):
        return setting
    if setting.attribute is not None:
        return _attribute(states, setting.id, setting.attribute)
    seen = states.get(setting.id)
    return None if seen is None else seen.state


def _attribute(states, entity, attribute) -> Any:
    """The attribute of an entity, None when it has none or its device does not answer."""
    seen = states.get(entity)
    return None if seen is None or seen.state in UNREACHABLE else seen.attributes.get(attribute)


def _value(states, setting, limits=(-math.inf, math.inf)) -> float | None:
    """The number of a setting, None when it is missing. An entity that shows a number outside the limits a literal has
    to keep counts as missing: a slip in a helper must not reach a device."""
    return _within(_number(_held_by(states, setting)), limits)


def _within(number, limits) -> float | None:
    return number if number is not None and limits[0] <= number <= limits[1] else None


def _mode(states, setting) -> Mode | None:
    held = _held_by(states, setting)
    return held if isinstance(held, Mode) else MODES.get(held)


def _degrees(states, setting, limits) -> int | None:
    """Whole degrees the user set, None when missing; a fraction is not cut off but counts as missing."""
    value = _value(states, setting, limits)
    return int(value) if value is not None and value.is_integer() else None


def _boost(states, setting, limits) -> int:
    value = _degrees(states, setting, limits)
    if value is None:
        lowest, highest = limits
        raise Incomplete(f"{setting} has no whole number of degrees from {lowest} to {highest}")
    return value


def _time(states, setting) -> datetime.time:
    time = _clock(states, setting)
    if time is None:  # only an entity can lack its time: a literal was read with the profile
        raise Incomplete(f"{setting} is missing or has no time: {states.get(setting.id)}")
    return time


def _clock(states, setting) -> datetime.time | None:
    """The time of a setting, None when it is missing."""
    held = _held_by(states, setting)
    if isinstance(held, datetime.time):
        return held
    try:
        return datetime.time.fromisoformat(held)
    except (TypeError, ValueError):
        return None


def _group(make, **values):
    """The settings of one rule, None when any of them is missing: that rule alone then does nothing."""
    return None if None in values.values() else make(**values)


def _window(states, window) -> WaterWindow | None:
    return _group(WaterWindow, start=_clock(states, window.start), end=_clock(states, window.end),
                  value=_value(states, window.value, WATER_RANGE))


def _reading(states, entity) -> Reading | None:
    value = _value(states, entity)
    return None if value is None else Reading(value, states[entity.id].age)


def _unit(states, entity) -> Unit | None:
    """What the unit reports; an unreachable one still shows its range, so the state is looked at first."""
    seen = states.get(entity)
    if seen is None or seen.state in UNREACHABLE:
        return None
    low, high = _number(seen.attributes.get("min_temp")), _number(seen.attributes.get("max_temp"))
    if low is None or high is None:
        return None
    return Unit(setpoint=_number(seen.attributes.get("temperature")), low=low, high=high)


def _floor(states, floor) -> Floor:
    """One floor; without a probe reading its value is the thermostat's own temperature."""
    value = _value(states, floor.probe)
    if value is None:
        value = _number(_attribute(states, floor.unit, "current_temperature"))
    unit, high = None, _number(_attribute(states, floor.unit, "max_temp"))
    if high is not None:
        unit = FloorUnit(on=states[floor.unit].state == HEATS, high=high,
                         setpoint=_number(_attribute(states, floor.unit, "temperature")))
    return Floor(target=_value(states, floor.target, FLOOR_RANGE), value=value, unit=unit)


def _water(states, water) -> Water:
    """The heat pump; its offset counts only together with the range it may be set in."""
    offset = _value(states, Entity(water.offset))
    low, high = (_number(_attribute(states, water.offset, end)) for end in ("min", "max"))
    if low is None or high is None:
        offset = None
    return Water(_mode(states, water.mode), offset, low, high)


def _rail(states, rail) -> Rail:
    plug = states.get(rail.plug)
    if plug is not None and plug.state in UNREACHABLE:
        plug = None
    return Rail(
        temperature=_reading(states, rail.temperature), humidity=_reading(states, rail.humidity),
        hall_temperature=_value(states, rail.hall_temperature), hall_humidity=_value(states, rail.hall_humidity),
        on=None if plug is None else plug.state == ON, changed_ago=None if plug is None else plug.changed)
