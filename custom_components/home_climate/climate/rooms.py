"""The rooms rule: the target of each room now and the setpoint its AC unit needs to reach it."""
import dataclasses
import datetime
import math
import types

from .model import Mode, RoomMemory, RoomReport, SetRoomSetpoint
from .windows import inside

RULE = "rooms"  # the name its commands carry
HALF = 0.5  # °C; added before the floor it makes the rounding half up


def rooms(snapshot, memory):
    """The commands, the new memory and the report of every room."""
    commands, memories, report = [], dict(memory), {}
    for name, room in snapshot.rooms.items():
        before = memories.get(name, RoomMemory())
        report[name], after = _room(snapshot, room, before)
        if after != before:
            memories[name] = after
        wanted = report[name].setpoint
        if wanted is not None and room.unit.setpoint != wanted:
            commands.append(SetRoomSetpoint(RULE, name, wanted))
    return commands, types.MappingProxyType(memories), types.MappingProxyType(report)


def _room(snapshot, room, memory):
    """The report of one room and its new memory."""
    if snapshot.settings.missing is not None:
        return RoomReport(None, memory.call, False, None, "schedule missing"), memory
    if snapshot.mode is Mode.HEATING and room.preheat:
        memory = dataclasses.replace(memory, preheat_until=_preheat_until(snapshot, room, memory))
    target = _target(snapshot, room, memory)
    skipped = _skipped(snapshot.mode, target, room.unit)
    by_air = False
    setpoint = None
    if skipped is None:
        setpoint = target
        if room.air is not None:
            by_air = room.air.age <= snapshot.settings.tuning.stale and room.panel is not None
            if by_air:
                memory = _called(snapshot, room.air.value, target, memory)
                setpoint = _beyond_panel(snapshot, room.panel, target, memory)
        setpoint = min(max(setpoint, room.unit.low), room.unit.high)
        memory = dataclasses.replace(memory, offset=int(setpoint - target) if by_air else 0)
        setpoint = _half_up(setpoint)
    return RoomReport(target, memory.call, by_air, setpoint, skipped), memory


def _skipped(mode, target, unit):
    """Why the room gets no decision, None when it gets one."""
    if mode is None:
        return "pump mode unknown"
    if target is None:
        return "setpoint missing"
    if unit is None:
        return "unit unreachable"
    if unit.setpoint is None:
        return "unit reports no setpoint"
    return None


def _preheat_until(snapshot, room, memory):
    """The day start that ends the preheat that is on now, None when none is."""
    now, day_start = snapshot.now, snapshot.settings.day_start
    begun = memory.preheat_until is not None and memory.preheat_until > now and not room.preheat_waits
    # Both windows end at day start, so being in either is being in the longer one.
    due = any(start is not None and inside(start, day_start, now.time())
              for start in (snapshot.settings.preheat_start, room.preheat_start))
    if not begun and not due:
        return None
    end = datetime.datetime.combine(now.date(), day_start)
    if end <= now:
        end += datetime.timedelta(days=1)
    # The user may move day start behind `now` during a preheat: it then ends as begun, not a day later.
    return min(end, memory.preheat_until) if begun else end


def _target(snapshot, room, memory):
    """The room's target now, None when the pump mode or the user's setpoint is missing."""
    settings, time = snapshot.settings, snapshot.now.time()
    if snapshot.mode is None:
        return None
    if snapshot.mode is Mode.COOLING:
        precool = inside(settings.precool_start, settings.day_start, time)
        base, boost = room.cool, settings.precool_boost if precool else 0
    elif room.preheat and inside(settings.preheat_start, settings.day_start, time):
        base, boost = room.heat_day, settings.preheat_boost
    elif room.preheat and memory.preheat_until is not None:
        base, boost = room.heat_day, 0
    elif inside(settings.night_start, settings.day_start, time):
        base, boost = room.heat_night, 0
    else:
        base, boost = room.heat_day, 0
    return None if base is None else base + boost


def _called(snapshot, air, target, memory):
    """The memory after the air had its say: the call changes no sooner than the dwell after its last change."""
    tuning = snapshot.settings.tuning
    if snapshot.mode is Mode.COOLING:
        starts, ends = air >= target + tuning.hysteresis, air <= target
    else:
        starts, ends = air <= target - tuning.hysteresis, air >= target
    want = starts or (memory.call and not ends)
    settled = memory.since is None or (snapshot.now - memory.since).total_seconds() >= tuning.dwell
    if want == memory.call or not settled:
        return memory
    return dataclasses.replace(memory, call=want, since=snapshot.now)


def _beyond_panel(snapshot, panel, target, memory):
    """The setpoint kept clearly on the side of the panel's reading that makes the unit follow the call."""
    tuning = snapshot.settings.tuning
    setpoint = target + memory.offset
    up = memory.call != (snapshot.mode is Mode.COOLING)
    if up and setpoint < panel + tuning.margin:
        return _half_up(panel) + tuning.push
    if not up and setpoint > panel - tuning.margin:
        return _half_up(panel) - tuning.push
    return setpoint


def _half_up(value):
    return math.floor(value + HALF)
