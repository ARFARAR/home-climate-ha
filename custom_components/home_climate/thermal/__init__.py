"""How a room's temperature moves: its model fitted to recorded history, and predictions with it."""
import bisect
import dataclasses
import math

# A day of quarter-hour steps: fewer usable steps cannot hold one daily cycle of the outdoor air and the sun.
MIN_STEPS = 96
# Smallest pivot of the scaled normal equations. A pivot is the share of a drive's variation that the drives before
# it do not explain; below a billionth it is rounding, not data (a drive that is a combination of the others leaves
# 0 to 5e-16, the tests' weather leaves 0.04).
SINGULAR = 1e-9
ALWAYS = 1.0  # the drive of `base`: it acts all the time
FITTED_ALWAYS = ("loss", "base")  # never left out: loss must be identified, base takes everything else


@dataclasses.dataclass(frozen=True)
class Drive:
    """What acts on a room during one step."""

    outdoor: float | None  # °C
    heating: float | None  # share of the step the unit delivered heat, 0..1
    sun: float | None  # W/m² on the room's facade


@dataclasses.dataclass(frozen=True)
class Step:
    """One step of a room's history: the room's temperature at its start and what acted on it during it."""

    room: float | None  # °C
    outdoor: float | None
    heating: float | None
    sun: float | None


@dataclasses.dataclass(frozen=True)
class Model:
    """dT/dt = loss·(outdoor − room) + heat·heating + sun·irradiance + base, in °C per hour."""

    loss: float | None  # 1/h
    heat: float | None  # °C/h while the unit delivers heat; None when the history never varied heating
    sun: float | None  # °C/h per W/m²; None when the history never varied the sun
    base: float | None  # °C/h of everything else
    error: float  # root mean square of the fit's residual, °C per step
    steps: int | None = None  # usable steps the fit used; None for a model not fitted


class NotEnoughData(Exception):
    """The history cannot identify the model."""


def fit(steps, hours):
    """Least-squares fit of the model to consecutive steps. A step is used only when all of it and the room of
    the next step are known: a room gap leaves out its step and the one before, a drive gap only its step."""
    rows = [(now, after) for now, after in zip(steps, steps[1:]) if _known(now) and after.room is not None]
    if len(rows) < MIN_STEPS:
        raise NotEnoughData(f"{len(rows)} usable steps, {MIN_STEPS} needed")
    rates = [(after.room - now.room) / hours for now, after in rows]
    columns = {"loss": [now.outdoor - now.room for now, _ in rows], "heat": [now.heating for now, _ in rows],
               "sun": [now.sun for now, _ in rows], "base": [ALWAYS] * len(rows)}
    if _constant(columns["loss"]):
        raise NotEnoughData("the difference between outdoor and room never varied")
    names = [name for name, values in columns.items() if name in FITTED_ALWAYS or not _constant(values)]
    coefficients = dict.fromkeys(columns)  # a drive that never varied keeps None
    coefficients.update(zip(names, _least_squares([columns[name] for name in names], rates)))
    residuals = [hours * (rate - sum(coefficients[name] * columns[name][row] for name in names))
                 for row, rate in enumerate(rates)]
    error = math.sqrt(sum(residual * residual for residual in residuals) / len(residuals))
    return Model(**coefficients, error=error, steps=len(rows))


def predict(model, room, drives, hours):
    """The room's temperature after each step, from its temperature now and the drives of the steps."""
    rooms = []
    for drive in drives:
        room += hours * sum(_effect(name, coefficient, push) for name, coefficient, push in (
            ("loss", model.loss, drive.outdoor - room), ("heat", model.heat, drive.heating),
            ("sun", model.sun, drive.sun), ("base", model.base, ALWAYS)))
        rooms.append(room)
    return rooms


def on_grid(points, start, hours, count):
    """Time-weighted mean of irregular history `(time in hours, value)` on `count` steps of `hours` from `start`.

    A value holds until the next point, the last one to the end of the grid. A step is None when it starts before
    the first point, or when any part of it falls under a value None (a gap in the history)."""
    times = [time for time, _ in points]
    if any(later < earlier for earlier, later in zip(times, times[1:])):
        raise ValueError("points are not ordered by time")
    return [_mean(points, times, start + step * hours, start + (step + 1) * hours) for step in range(count)]


def _known(step):
    return None not in (step.room, step.outdoor, step.heating, step.sun)


def _constant(values):
    return all(value == values[0] for value in values)


def _effect(name, coefficient, push):
    if coefficient is None:
        if push != 0:
            raise ValueError(f"the model does not know the effect of {name}")
        return 0.0
    return coefficient * push


def _least_squares(columns, targets):
    """Coefficients of the columns that best explain the targets, from the normal equations. Each column is
    scaled to unit length first, so that one pivot threshold fits drives of any unit."""
    scales = [math.sqrt(sum(value * value for value in column)) for column in columns]
    units = [[value / scale for value in column] for column, scale in zip(columns, scales)]
    matrix = [[sum(a * b for a, b in zip(left, right)) for right in units] for left in units]
    vector = [sum(a * b for a, b in zip(column, targets)) for column in units]
    return [value / scale for value, scale in zip(_solve(matrix, vector), scales)]


def _solve(matrix, vector):
    """Gaussian elimination with partial pivoting; NotEnoughData when the system is singular."""
    rows = [row + [value] for row, value in zip(matrix, vector)]
    size = len(rows)
    for column in range(size):
        pivot = max(range(column, size), key=lambda row: abs(rows[row][column]))
        if abs(rows[pivot][column]) < SINGULAR:
            raise NotEnoughData("the drives moved together: their effects cannot be told apart")
        rows[column], rows[pivot] = rows[pivot], rows[column]
        for row in range(column + 1, size):
            factor = rows[row][column] / rows[column][column]
            rows[row] = [a - factor * b for a, b in zip(rows[row], rows[column])]
    solution = [0.0] * size
    for row in reversed(range(size)):
        known = sum(rows[row][column] * solution[column] for column in range(row + 1, size))
        solution[row] = (rows[row][size] - known) / rows[row][row]
    return solution


def _mean(points, times, low, high):
    first = bisect.bisect_right(times, low) - 1  # the point whose value holds at the step's start
    if first < 0:
        return None
    total = covered = 0.0
    for index in range(first, bisect.bisect_left(times, high)):
        begin = max(times[index], low)
        end = min(times[index + 1], high) if index + 1 < len(times) else high
        if end > begin:
            value = points[index][1]
            if value is None:
                return None
            total += value * (end - begin)
            covered += end - begin
    return total / covered
