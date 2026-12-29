"""Where a room's temperature is going: the preheat it needs by a given moment, and how far the model is from the
recorded past."""
import bisect
import dataclasses
import datetime
import math
from collections.abc import Iterable, Sequence

from ..thermal import Drive, Model, on_grid, predict
from .sun import Facade, Place, facade_irradiance, position, utc

STEP_HOURS = 0.25  # a quarter of an hour, the grid the thermal model is fitted on
STEP = datetime.timedelta(hours=STEP_HOURS)
HOUR = datetime.timedelta(hours=1)  # how long the weather of an `Hour` holds
IDLE, HEATS = 0.0, 1.0  # the share of a step the unit heats: not at all, all of it
NO_SETPOINT = -math.inf  # °C, what a room without a thermostat is never below


@dataclasses.dataclass(frozen=True)
class Hour:
    """The weather of one hour from `at` on."""

    at: datetime.datetime
    outdoor: float  # °C
    cloud: float | None  # % of the sky


@dataclasses.dataclass(frozen=True)
class Held:
    """The setpoint a room's thermostat keeps from `at` on, until the next one."""

    at: datetime.datetime
    setpoint: float  # °C


@dataclasses.dataclass(frozen=True)
class Point:
    """One recorded moment of a room; None is a gap."""

    at: datetime.datetime
    room: float | None  # °C
    heating: bool | None
    outdoor: float | None  # °C
    cloud: float | None  # %


@dataclasses.dataclass(frozen=True)
class Plan:
    """The preheat one room needs by one moment."""

    free: float  # °C at that moment without any preheat
    needed: bool
    start: datetime.datetime | None  # None when not needed
    reachable: bool


@dataclasses.dataclass(frozen=True)
class Error:
    """How far the predictions of one horizon were from the record, °C; None without a prediction."""

    mean_abs: float | None
    bias: float | None  # predicted minus recorded
    count: int


class NoForecast(Exception):
    """The weather does not cover the time asked for."""


def trajectory(model: Model, room: float, start: datetime.datetime, steps: int, weather: Iterable[Hour],
               heating: Sequence[float], place: Place, facades: Sequence[Facade],
               hold: float | Sequence[Held] | None = None) -> list[float]:
    """The room's temperature after each step from `start`; with `hold` it is never below the setpoint in force at
    the step's start."""
    begin = utc(start)
    idle = _idle_drives(model, begin, steps, weather, place, facades)
    drives = [dataclasses.replace(drive, heating=share) for drive, share in zip(idle, heating, strict=True)]
    return _run(model, room, drives, _setpoints(hold, begin, steps))


def plan(model: Model, room: float, now: datetime.datetime, ready_at: datetime.datetime, target: float,
         weather: Iterable[Hour], place: Place, facades: Sequence[Facade],
         hold: float | Sequence[Held] | None = None) -> Plan:
    """The latest start of an uninterrupted preheat that has the room at `target` at `ready_at`."""
    begin, end = utc(now), utc(ready_at)
    if end <= begin:
        raise ValueError(f"{ready_at} is not after {now}")
    steps = max(1, round((end - begin) / STEP))
    idle = _idle_drives(model, begin, steps, weather, place, facades)
    heated = [dataclasses.replace(drive, heating=HEATS) for drive in idle]
    setpoints = _setpoints(hold, begin, steps)
    rooms = [room, *_run(model, room, idle, setpoints)]  # at the start of each step, and at the end
    free = rooms[-1]
    if free >= target:
        return Plan(free, needed=False, start=None, reachable=True)

    def reaches(step):
        return _run(model, rooms[step], heated[step:], setpoints[step:])[-1] >= target

    if not reaches(0):
        return Plan(free, needed=True, start=now, reachable=False)
    latest = next(step for step in reversed(range(steps)) if reaches(step))
    return Plan(free, needed=True, start=(begin + latest * STEP).astimezone(now.tzinfo), reachable=True)


def backtest(model: Model, points: Sequence[Point], place: Place, facades: Sequence[Facade],
             horizons: Iterable[float]) -> dict[float, Error]:
    """The model's error at each horizon (hours) over the recorded trace, a span started at every step of it."""
    rooms, drives = _recorded(model, points, place, facades)
    return {horizon: _error(model, rooms, drives, round(horizon / STEP_HOURS)) for horizon in horizons}


def _run(model, room, drives, setpoints):
    """`predict`, one step at a time: the thermostat may lift the room to the step's setpoint after any of them."""
    rooms = []
    for drive, setpoint in zip(drives, setpoints, strict=True):
        [room] = predict(model, room, [drive], STEP_HOURS)
        room = max(room, setpoint)
        rooms.append(room)
    return rooms


def _setpoints(hold, start, steps):
    """The setpoint in force at the start of each step."""
    if hold is None:
        return [NO_SETPOINT] * steps
    if isinstance(hold, (int, float)):
        return [hold] * steps
    ordered = sorted(((utc(held.at), held.setpoint) for held in hold), key=lambda timed: timed[0])
    times = [time for time, _ in ordered]
    setpoints = []
    for at in (start + step * STEP for step in range(steps)):
        index = bisect.bisect_right(times, at) - 1
        if index < 0:
            raise ValueError(f"no setpoint is in force at {at.isoformat()}")
        setpoints.append(ordered[index][1])
    return setpoints


def _idle_drives(model, start, steps, weather, place, facades):
    """What acts on the room in each step while its unit does not heat."""
    hours = sorted(((utc(hour.at), hour) for hour in weather), key=lambda timed: timed[0])
    times = [time for time, _ in hours]
    drives = []
    for at in (start + step * STEP for step in range(steps)):
        index = bisect.bisect_right(times, at) - 1
        if index < 0 or at >= times[index] + HOUR:
            raise NoForecast(f"no weather for {at.isoformat()}")
        hour = hours[index][1]
        sun = _sun(model, at, hour.cloud, place, facades)
        if sun is None:
            raise NoForecast(f"no cloud cover for {at.isoformat()}")
        drives.append(Drive(hour.outdoor, IDLE, sun))
    return drives


def _sun(model, at, cloud, place, facades):
    """W/m² on the room's facades at the middle of the step from `at`; None when the cloud cover is unknown. A
    model on which the sun has no effect needs neither."""
    if model.sun == 0:
        return 0.0
    if cloud is None:
        return None
    elevation, azimuth = position(at + STEP / 2, place)
    return sum(facade.share * facade_irradiance(elevation, azimuth, cloud, facade.azimuth) for facade in facades)


def _recorded(model, points, place, facades):
    """The room and the drives of every step of the trace, None where the trace has a gap."""
    if not points:
        return [], []
    start = utc(points[0].at)
    times, values = [], []
    for point in points:
        at = utc(point.at)
        if times and at - times[-1] > STEP:  # nobody recorded: the last point says nothing about this time
            times.append(times[-1] + STEP)
            values.append(Point(times[-1], None, None, None, None))
        times.append(at)
        values.append(point)
    hours = [(time - start) / HOUR for time in times]
    count = (times[-1] - start) // STEP + 1

    def grid(field):
        return on_grid([(hour, getattr(point, field)) for hour, point in zip(hours, values)], 0.0, STEP_HOURS, count)

    drives = []
    for step, (outdoor, heating, cloud) in enumerate(zip(grid("outdoor"), grid("heating"), grid("cloud"))):
        sun = _sun(model, start + step * STEP, cloud, place, facades)
        drives.append(None if None in (outdoor, heating, sun) else Drive(outdoor, heating, sun))
    return grid("room"), drives


def _error(model, rooms, drives, steps):
    """The error of the predictions `steps` ahead; a span with a gap anywhere in it is left out."""
    misses = [predict(model, rooms[first], drives[first:first + steps], STEP_HOURS)[-1] - rooms[first + steps]
              for first in range(len(rooms) - steps)
              if None not in rooms[first:first + steps + 1] and None not in drives[first:first + steps]]
    if not misses:
        return Error(None, None, 0)
    return Error(sum(map(abs, misses)) / len(misses), sum(misses) / len(misses), len(misses))
