"""Windows on the clock."""


def inside(start, end, time):
    """Whether the clock time is in `start <= time < end`; the window may pass midnight, equal ends are no window."""
    if start <= end:
        return start <= time < end
    return time >= start or time < end
