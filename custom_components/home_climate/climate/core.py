"""The decision of a moment: every rule asked in turn, their commands joined."""
from .floors import RULE as FLOORS_RULE
from .floors import floors
from .model import Decision, Memory
from .rail import RULE as RAIL_RULE
from .rail import rail
from .rooms import RULE as ROOMS_RULE
from .rooms import rooms
from .water import RULE as WATER_RULE
from .water import water

RULES = (ROOMS_RULE, FLOORS_RULE, WATER_RULE, RAIL_RULE)  # in the order their commands are joined


def decide(snapshot, memory):
    """The commands, the new memory and the report for this snapshot."""
    room_commands, room_memory, room_report = rooms(snapshot, memory.rooms)
    floor_commands, floor_memory, floor_report = floors(snapshot, memory.floors)
    water_commands, water_memory, water_report = water(snapshot, memory.water)
    rail_commands, rail_report = rail(snapshot)
    return Decision(
        commands=(*room_commands, *floor_commands, *water_commands, *rail_commands),
        memory=Memory(room_memory, floor_memory, water_memory),
        report=room_report, floors=floor_report, water=water_report, rail=rail_report)
