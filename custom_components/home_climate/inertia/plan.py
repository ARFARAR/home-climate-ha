"""When a room with walls and a slow unit has to start warming."""
import datetime
from collections.abc import Sequence

from ..forecast import Plan
from ..forecast.sun import utc
from .model import STEP_HOURS, Moment, RoomModel, State, stepper

STEP = datetime.timedelta(hours=STEP_HOURS)
QUARTER = 3  # steps: the grid of the starts
IDLE, HEATS = 0.0, 1.0  # the share of a step the unit heats: not at all, all of it


def plan(model: RoomModel, state: State, now: datetime.datetime, ready_at: datetime.datetime, target: float,
         drives: Sequence[Moment], setpoints: Sequence[float]) -> Plan:
    """The latest quarter of an hour from which heating without a pause has the air at `target` at `ready_at`. Before
    it a thermostat keeps the setpoints; `drives` and `setpoints` are those of each step from `now` on."""
    begin, end = utc(now), utc(ready_at)
    if end <= begin:
        raise ValueError(f"{ready_at} is not after {now}")
    steps = max(1, round((end - begin) / STEP))
    if min(len(drives), len(setpoints)) < steps:
        raise ValueError(f"{len(drives)} drives and {len(setpoints)} setpoints for {steps} steps")
    acts = [(drive.outdoor, drive.sun, drive.water, setpoint) for drive, setpoint in zip(drives[:steps], setpoints)]
    if any(outdoor is None or sun is None for outdoor, sun, _, _ in acts):
        raise ValueError("the outdoor air or the sun of a step is missing")
    step = stepper(model)

    def ready(start):
        """The air at `ready_at` when the preheat starts at this step."""
        reached = state.air, state.mass, state.emitter, state.unexplained
        for index, (outdoor, sun, water, setpoint) in enumerate(acts):
            heating = HEATS if index >= start or reached[0] < setpoint else IDLE
            reached = step(*reached, heating, outdoor, sun, water)
        return reached[0]

    free = ready(steps)
    if free >= target:
        return Plan(free, needed=False, start=None, reachable=True)
    if ready(0) < target:
        return Plan(free, needed=True, start=now, reachable=False)
    early, late = 0, (steps - 1) // QUARTER  # an earlier start never leaves the air colder
    while early < late:
        middle = (early + late + 1) // 2
        if ready(middle * QUARTER) >= target:
            early = middle
        else:
            late = middle - 1
    return Plan(free, needed=True, start=(begin + early * QUARTER * STEP).astimezone(now.tzinfo), reachable=True)
