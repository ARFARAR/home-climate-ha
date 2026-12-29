"""One lesson: a new model is learned, examined on days it has not seen, and taken only when it is better."""
import dataclasses
from collections.abc import Sequence

from .fit import NotEnoughHistory, learn, misses
from .model import DAY_STEPS, Moment, RoomModel

EXAM_STEPS = 2 * DAY_STEPS  # the newest days: two mornings, and still most of the history to learn from
GOOD_ENOUGH = 0.5  # °C, the mean error 6 h ahead up to which the start of a preheat may depend on the model


@dataclasses.dataclass(frozen=True)
class Lesson:
    """What a lesson came to."""

    model: RoomModel | None  # the one to go on with; None when nothing is known yet
    taken: bool  # whether it is a new one
    usable: bool  # whether it is good enough to start a preheat by
    error: float | None  # °C, its mean error 6 h ahead on the newest two days; None when it was not examined
    reason: str | None  # why nothing was learned; None when it was


def lesson(moments: Sequence[Moment], known: RoomModel | None, rival: float | None) -> Lesson:
    """Learn from the history, starting from the known model; `rival` is the error of the hand-given one on the newest
    two days, None without one."""
    exam = max(0, len(moments) - EXAM_STEPS)
    try:
        model = learn(moments[:exam], known)
        error = misses(model, moments, exam).mean_abs
        if error is None:
            raise NotEnoughHistory("the newest two days have no six hours without a gap or an open window")
        known_error = None if known is None else misses(known, moments, exam).mean_abs
        taken = known_error is None or error < known_error
        if taken:
            model = learn(moments, model)
        else:
            model, error = known, known_error
    except NotEnoughHistory as missing:
        return Lesson(known, taken=False, usable=False, error=None, reason=str(missing))
    return Lesson(model, taken, usable=error <= GOOD_ENOUGH and (rival is None or error <= rival), error=error,
                  reason=None)
