"""The water rule: the heat pump's leaving-water offset, raised or lowered inside the season's cheap window."""
import dataclasses

from .model import Alert, ClearAlert, Mode, SetWaterOffset, WaterReport
from .windows import inside

RULE = "water"  # the name its commands carry
NO_OFFSET = 0.0  # °C outside the window
STUCK = "water_offset_stuck"  # the key of the alert, also the id of its notification
STUCK_TITLE = "Heat pump water offset may be stuck"
STUCK_MESSAGE = (
    "The heat pump does not answer, or neither heats nor cools, and the night window is over. Its leaving-water "
    "offset was last seen at {offset:g} °C and could not be returned to 0. Check it on the heat pump controller.")


def water(snapshot, memory):
    """The commands, the new memory and the report of the pump."""
    pump, settings = snapshot.water, snapshot.settings.water
    if pump is None:
        return [], memory, None
    if settings is None:
        return [], memory, WaterReport(None, "setting missing")
    time = snapshot.now.time()
    if pump.mode is None or pump.offset is None:
        commands, memory = _lost(settings, time, memory)
        return commands, memory, WaterReport(None, "pump unreachable")
    window = settings.cooling if pump.mode is Mode.COOLING else settings.heating
    wanted = window.value if inside(window.start, window.end, time) else NO_OFFSET
    wanted = min(max(wanted, pump.low), pump.high)
    commands = [] if pump.offset == wanted else [SetWaterOffset(RULE, wanted)]
    if memory.alerted:
        commands.append(ClearAlert(RULE, STUCK))
    return commands, dataclasses.replace(memory, last_offset=pump.offset, alerted=False), WaterReport(wanted, None)


def _lost(settings, time, memory):
    """The alert, once, when an unreachable pump was left with an offset and no window is open."""
    in_window = any(inside(window.start, window.end, time) for window in (settings.heating, settings.cooling))
    if in_window or memory.alerted or memory.last_offset in (None, NO_OFFSET):
        return [], memory
    alert = Alert(RULE, STUCK, STUCK_TITLE, STUCK_MESSAGE.format(offset=memory.last_offset))
    return [alert], dataclasses.replace(memory, alerted=True)
