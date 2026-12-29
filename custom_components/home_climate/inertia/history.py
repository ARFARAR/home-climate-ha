"""What a room lived through, a row for every five minutes."""
import bisect
import dataclasses
import datetime
import math
from collections.abc import Callable, Sequence
from typing import Any

from ..forecast.sun import utc
from .model import DAY_STEPS, STEP_HOURS, Moment

DAYS = 16  # two weeks to learn from and the two days of the exam
STEP = datetime.timedelta(hours=STEP_HOURS)
EPOCH = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)  # the steps are counted from here
DECIMALS = 2  # finer than any sensor, and it keeps the file small
UNKNOWN = Moment(None, None, None, None, None)


@dataclasses.dataclass(frozen=True)
class History:
    """The rows of one room in the order of time: (step, room, heating, outdoor, cloud, water), None for a value that
    was not known. A step nobody recorded has no row."""

    rows: tuple[tuple[int | float | None, ...], ...] = ()

    def with_row(self, at: datetime.datetime, room: float | None, heating: bool | None, outdoor: float | None,
                 cloud: float | None, water: float | None) -> "History":
        """The history with this moment too, unless its step has a row; rows too old or later than it are dropped."""
        step = (utc(at) - EPOCH) // STEP
        first = bisect.bisect_right(self.rows, step - DAYS * DAY_STEPS, key=_step)
        kept = self.rows[first:bisect.bisect_right(self.rows, step, key=_step)]
        if kept and _step(kept[-1]) == step:
            return History(kept)
        values = (room, None if heating is None else float(heating), outdoor, cloud, water)
        return History((*kept, _checked((step, *(None if value is None else round(value, DECIMALS)
                                                 for value in values)))))

    def moments(self, irradiance: Callable[[datetime.datetime, float | None], float | None]) -> list[Moment]:
        """A moment for each step from the first row to the last; `irradiance` turns the middle of a step (UTC) and
        its cloud cover into W/m² on the room's facades."""
        moments = []
        for step, room, heating, outdoor, cloud, water in self.rows:
            moments += [UNKNOWN] * (step - _step(self.rows[0]) - len(moments))
            moments.append(Moment(room, heating, outdoor, irradiance(EPOCH + (step + 0.5) * STEP, cloud), water))
        return moments

    def to_json(self) -> list[list[int | float | None]]:
        """The history as plain JSON types."""
        return [list(row) for row in self.rows]

    @classmethod
    def from_json(cls, stored: Sequence[Sequence[Any]]) -> "History":
        """The history `to_json` made this of; anything else raises."""
        rows = tuple(_checked(tuple(row)) for row in stored)
        if any(_step(later) <= _step(earlier) for earlier, later in zip(rows, rows[1:])):
            raise ValueError("the rows are not in the order of time")
        return cls(rows)


def _step(row):
    return row[0]


def _checked(row):
    step, _room, _heating, _outdoor, _cloud, _water = row
    if type(step) is not int:
        raise TypeError(f"{step!r} is no number of a step")
    if not all(value is None or math.isfinite(value) for value in row):
        raise ValueError(f"not a number in {row}")
    return row
