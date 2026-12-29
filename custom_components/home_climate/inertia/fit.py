"""The numbers of a room, learned from its history by predicting hours ahead, and how far such predictions are."""
import dataclasses
import math
from collections.abc import Sequence

from ..thermal import solve
from .filter import held, open_window, track
from .model import DAY_STEPS, HOUR_STEPS, LIMITS, Moment, RoomModel, stepper

WARM_UP = 12 * HOUR_STEPS  # steps after a start until the filter has found the walls
AHEAD_HOURS = 6  # how far ahead a model is examined: about the longest preheat of a slow floor

# What a history must hold: a few daily cycles, and the unit long enough on and off to tell its heat from the rest.
MIN_DAYS = 3
MIN_HEATING_HOURS = MIN_IDLE_HOURS = 6

# The free runs a model is learned on.
RUN_EVERY = 6 * HOUR_STEPS  # steps between their starts: night, morning, day and evening of each day
RUN_HOURS = 8  # a night
UNSURE = 0.2  # °C, a miss that weighs as much as one spread of an expected number
MISS_BOUND = 8.0  # of those weights: a guest or a stove may not outweigh the other days

# What is usual: the middle of each number and its spread, of its logarithm for all but `base`.
USUAL = RoomModel(exchange=1.5, loss=0.12, ratio=0.12, sun=0.0025, heat=3.0, lag=0.5, base=0.0)
SPREAD = RoomModel(exchange=0.7, loss=0.7, ratio=0.7, sun=0.8, heat=1.0, lag=1.5, base=0.5)
DELAYS = 0.08, 0.6, 2.0  # hours: a convector, a radiator, a floor; a descent sees only the slope it starts on

# The descent (Levenberg and Marquardt).
ROUNDS = 15  # rooms of the simulator need four to nine
TRIES = 6  # steps tried in a round, each shorter than the one before
NUDGE = 0.01  # the change of a number that shows its effect
LONGEST_MOVE = 0.7  # in a round, about a doubling
DAMPING, LEAST_DAMPING, EASED, STIFFENED = 0.1, 0.001, 5.0, 6.0  # at first, at least, and its change per step
WORTH = 0.3  # a round that improves less ends the descent: a fraction of one miss


class NotEnoughHistory(Exception):
    """The history cannot teach the numbers of the room."""


@dataclasses.dataclass(frozen=True)
class Miss:
    """How far the predictions 6 h ahead were from the record, °C; None without a prediction."""

    mean_abs: float | None
    bias: float | None  # predicted minus recorded
    count: int


def learn(moments: Sequence[Moment], start: RoomModel | None = None) -> RoomModel:
    """The numbers that predict this history best 1 to 8 hours ahead, from `start` or from three usual units."""
    record = _Record(moments)
    _require_enough(record)
    runs = [(first, min(RUN_HOURS, (record.reach[first] - first) // HOUR_STEPS))
            for first in range(0, len(moments), RUN_EVERY) if record.ready[first]]
    if not any(hours for _, hours in runs):
        raise NotEnoughHistory("no hour without a gap or an open window after the filter has warmed up")
    starts = [start] if start is not None else [dataclasses.replace(USUAL, lag=lag) for lag in DELAYS]
    return min((_descend(record, runs, model) for model in starts), key=lambda found: found[0])[1]


def misses(model: RoomModel, moments: Sequence[Moment], first: int) -> Miss:
    """The errors 6 h ahead of the runs from every hour from index `first` on."""
    record = _Record(moments)
    states, step, steps = record.track(model), stepper(model), AHEAD_HOURS * HOUR_STEPS
    errors = []
    for begin in range(first, len(moments) - steps, HOUR_STEPS):
        end = begin + steps
        if record.ready[begin] and record.reach[begin] >= end and record.rooms[end] is not None:
            errors.append(_run(step, states[begin], record.drives[begin:end])[0] - record.rooms[end])
    if not errors:
        return Miss(None, None, 0)
    return Miss(sum(map(abs, errors)) / len(errors), sum(errors) / len(errors), len(errors))


class _Record:
    """A history as the loops need it, none of it depending on a model."""

    def __init__(self, moments):
        self.rooms = [moment.room for moment in moments]
        self.drives = held(moments)
        self.opened = open_window(moments)
        count = len(moments)
        self.ready = []  # whether a run may start at the moment
        started = None
        for index, (room, drive, opened) in enumerate(zip(self.rooms, self.drives, self.opened)):
            if drive is None:
                started = None
            elif started is None and room is not None:
                started = index
            self.ready.append(started is not None and index - started >= WARM_UP and room is not None and not opened)
        self.reach = list(range(count))  # the last moment a run from here comes to without a gap or an open window
        for index in reversed(range(count - 1)):
            if self.drives[index] is not None and not self.opened[index + 1]:
                self.reach[index] = self.reach[index + 1]

    def track(self, model):
        return track(model, self.rooms, self.drives, self.opened)


def _require_enough(record):
    heating = [drive[0] for room, drive, opened in zip(record.rooms, record.drives, record.opened)
               if room is not None and drive is not None and not opened]
    hours, heated = len(heating) / HOUR_STEPS, sum(heating) / HOUR_STEPS
    if len(heating) < MIN_DAYS * DAY_STEPS:
        raise NotEnoughHistory(f"{hours:.0f} usable hours, {MIN_DAYS} days needed")
    if heated < MIN_HEATING_HOURS:
        raise NotEnoughHistory(f"{heated:.0f} hours of heating, {MIN_HEATING_HOURS} needed")
    if hours - heated < MIN_IDLE_HOURS:
        raise NotEnoughHistory(f"{hours - heated:.0f} hours without heating, {MIN_IDLE_HOURS} needed")


def _run(step, state, drives):
    for drive in drives:
        state = step(*state, *drive)
    return state


def _descend(record, runs, model):
    """The cost and the model at the bottom of the slope that `model` stands on."""
    place = _to_place(model)
    residuals = _residuals(record, runs, place)
    cost, damping = _squares(residuals), DAMPING
    for _ in range(ROUNDS):
        slopes = []
        for which in range(len(place)):
            nudged = [*place[:which], place[which] + NUDGE, *place[which + 1:]]
            slopes.append([(after - before) / NUDGE
                           for before, after in zip(residuals, _residuals(record, runs, nudged))])
        matrix = [[sum(a * b for a, b in zip(left, right)) for right in slopes] for left in slopes]
        downhill = [-sum(a * b for a, b in zip(slope, residuals)) for slope in slopes]
        before = cost
        for _ in range(TRIES):
            damped = [[value * (1 + damping) if row == column else value for column, value in enumerate(values)]
                      for row, values in enumerate(matrix)]
            tried = [value + max(-LONGEST_MOVE, min(LONGEST_MOVE, move))
                     for value, move in zip(place, solve(damped, downhill))]
            tried_residuals = _residuals(record, runs, tried)
            if _squares(tried_residuals) < cost:
                place, residuals, cost = tried, tried_residuals, _squares(tried_residuals)
                damping = max(LEAST_DAMPING, damping / EASED)
                break
            damping *= STIFFENED
        if before - cost < WORTH:
            break
    return cost, _to_model(place)


def _residuals(record, runs, place):
    """All that the descent makes small: the bounded misses of the free runs, and how unusual the numbers are."""
    model = _to_model(place)
    states, step, rooms, drives = record.track(model), stepper(model), record.rooms, record.drives
    residuals = [(value - middle) / spread for value, middle, spread in zip(place, _MIDDLE, _SPREADS)]
    for first, hours in runs:
        state = states[first]
        for begin in range(first, first + hours * HOUR_STEPS, HOUR_STEPS):
            end = begin + HOUR_STEPS
            state = _run(step, state, drives[begin:end])
            if rooms[end] is not None:
                residuals.append(max(-MISS_BOUND, min(MISS_BOUND, (state[0] - rooms[end]) / UNSURE)))
    return residuals


def _squares(values):
    return sum(value * value for value in values)


def _to_place(model):
    """The model as the descent moves it: logarithms, so that no number but `base` can become negative."""
    return [value if field == "base" else math.log(value)
            for field, value in ((field, _limited(field, getattr(model, field))) for field in LIMITS)]


def _to_model(place):
    """The model at a place; a number beyond its limits is held at them."""
    return RoomModel(**{field: _limited(field, value if field == "base" else math.exp(value))
                        for field, value in zip(LIMITS, place, strict=True)})


def _limited(field, value):
    low, high = LIMITS[field]
    return min(high, max(low, value))


_MIDDLE = _to_place(USUAL)
_SPREADS = [getattr(SPREAD, field) for field in LIMITS]
