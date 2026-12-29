"""The floors rule: each floor heated inside the cheap window, to be at its target when the window ends."""
import dataclasses
import datetime
import types

from .model import DONE, HEATING, IDLE, STOPPING, FloorMemory, FloorReport, SetFloor
from .windows import inside

RULE = "floors"  # the name its commands carry
DAY = datetime.timedelta(days=1)
HOUR = datetime.timedelta(hours=1)
NO_TARGET = "target missing"  # what the report says while nothing can be started
RATE_DIGITS = 1  # digits kept of a learned rate; more would only be noise of the probe


def floors(snapshot, memory):
    """The commands, the new memory and the report of every floor."""
    commands, memories, report = [], dict(memory), {}
    for name, floor in snapshot.floors.items():
        before = memories.get(name, FloorMemory())
        command, after, report[name] = _floor(snapshot, name, floor, before)
        if after != before:
            memories[name] = after
        if command is not None:
            commands.append(command)
    return commands, types.MappingProxyType(memories), types.MappingProxyType(report)


def _floor(snapshot, name, floor, memory):
    """The command of one floor or None, its new memory and its report."""
    settings = snapshot.settings.floors
    skipped = _skipped(settings, floor)
    if skipped is not None:
        # The end of the window is not known: a run of ours is ended now, and taken up again when it is.
        endless = settings is None and memory.state == HEATING and floor.unit is not None and floor.unit.on
        command = SetFloor(RULE, name, False) if endless else None
        return command, memory, FloorReport(None, memory.state, memory.rate, None, skipped)
    in_window = inside(settings.cheap_start, settings.cheap_end, snapshot.now.time())
    if in_window and floor.target is None:
        memory = dataclasses.replace(memory, inside=True)  # what is on now is switched off when the window ends
        return None, memory, FloorReport(None, memory.state, memory.rate, None, NO_TARGET)
    target = None if floor.target is None else int(min(floor.target, floor.unit.high))
    start_at = None
    if in_window:
        wanted, memory, start_at = _in_window(snapshot.now, settings, floor, target, memory)
        command = SetFloor(RULE, name, True, target) if wanted else None
    else:
        wanted_off, memory = _after_window(snapshot.now, settings.tuning, floor, memory)
        command = SetFloor(RULE, name, False) if wanted_off else None
    return command, memory, FloorReport(target, memory.state, _rate(memory, settings.tuning), start_at,
                                         NO_TARGET if target is None else None)


def _skipped(settings, floor):
    """Why the floor gets no decision, None when it gets one. A missing target is no reason: switching a floor off
    after the window needs none."""
    if settings is None:
        return "setting missing"
    if floor.unit is None:
        return "thermostat unreachable"
    return None


def _in_window(now, settings, floor, target, memory):
    """Whether to switch the floor on now, its new memory and when an idle floor is due."""
    memory = dataclasses.replace(memory, inside=True)
    unit, value = floor.unit, floor.value
    if memory.state == STOPPING and not unit.on:
        memory = FloorMemory(rate=memory.rate, inside=True)
    if memory.state == IDLE and not unit.on:
        start_at = _start_at(now, settings, target, value, _rate(memory, settings.tuning))
        if now < start_at:
            return False, memory, start_at
        run = FloorMemory(HEATING, started=now, start_value=value, peak=value, peak_at=now,
                          rate=memory.rate, inside=True)
        return True, run, start_at
    if memory.state != HEATING:
        return False, memory, None
    memory = _peaked(now, value, memory)
    if value is not None and value >= target:
        return False, dataclasses.replace(memory, state=DONE, rate=_learned(memory, settings.tuning)), None
    return not unit.on or unit.setpoint != target, memory, None


def _after_window(now, tuning, floor, memory):
    """Whether to switch the floor off now and its new memory."""
    if memory.state == HEATING:
        memory = _peaked(now, floor.value, memory)
        memory = dataclasses.replace(memory, state=STOPPING, rate=_learned(memory, tuning))
    if not floor.unit.on:
        return False, FloorMemory(rate=memory.rate)
    if memory.state == IDLE and not memory.inside:
        return False, memory  # switched on by hand since the window
    return True, dataclasses.replace(memory, state=STOPPING, inside=False)


def _start_at(now, settings, target, value, rate):
    """When the floor has to start to be ready the margin before the end of this window, never before its start."""
    start = datetime.datetime.combine(now.date(), settings.cheap_start)
    end = datetime.datetime.combine(now.date(), settings.cheap_end)
    if start > now:
        start -= DAY
    if end <= now:
        end += DAY
    hours = settings.tuning.fallback_hours if value is None else max(target - value, 0) / rate
    return max(end - hours * HOUR - datetime.timedelta(minutes=settings.margin_minutes), start)


def _peaked(now, value, memory):
    """The memory with a new highest reading; a run that began without a reading has none and teaches nothing."""
    if value is None or memory.peak is None or value <= memory.peak:
        return memory
    return dataclasses.replace(memory, peak=value, peak_at=now)


def _rate(memory, tuning):
    return tuning.rate if memory.rate is None else memory.rate


def _learned(memory, tuning):
    """The rate after the run: the old one mixed with the rise to the peak, or unchanged after too small a run."""
    if memory.peak is None:
        return memory.rate
    rise, took = memory.peak - memory.start_value, memory.peak_at - memory.started
    if rise < tuning.min_rise or took.total_seconds() < tuning.min_learn_seconds:
        return memory.rate
    mixed = (1 - tuning.learn_weight) * _rate(memory, tuning) + tuning.learn_weight * rise / (took / HOUR)
    return min(max(round(mixed, RATE_DIGITS), tuning.rate_min), tuning.rate_max)
