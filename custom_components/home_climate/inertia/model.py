"""A room as air and walls with a slow unit: its numbers, its state, and one step of its physics."""
import dataclasses
import math

STEP_HOURS = 1 / 12  # five minutes, the grid of everything here: a thermostat's cycle is a few of them
HOUR_STEPS = round(1 / STEP_HOURS)
DAY_STEPS = 24 * HOUR_STEPS
WATER_SPAN = 20.0  # °C the water is above the air when a unit gives the usual heat
TO_AIR, TO_WALLS = 0.8, 0.2  # where the heat of a unit goes: most warms the air, the rest shines on the walls
UNEXPLAINED_HOURS = 1.0  # people, cooking and doors come and go within about an hour
UNEXPLAINED_KEPT = math.exp(-STEP_HOURS / UNEXPLAINED_HOURS)  # the share left after a step


@dataclasses.dataclass(frozen=True)
class RoomModel:
    """The numbers of one room."""

    exchange: float  # 1/h, between the air and the walls
    loss: float  # 1/h, from the air to the outdoors
    ratio: float  # the heat the air stores as a share of what the walls store
    sun: float  # °C/h per W/m²
    heat: float  # °C/h of a unit at full heat
    lag: float  # hours a unit takes to come to 63 % of its heat, and to lose it
    base: float  # °C/h of everything that acts all the time


# The range of each number. Beyond it is no room, and inside it a step of five minutes stays stable.
LIMITS = {
    "exchange": (0.1, 8.0), "loss": (0.002, 0.6), "ratio": (0.01, 0.6), "sun": (0.00001, 0.05), "heat": (0.1, 20.0),
    "lag": (0.02, 6.0), "base": (-1.0, 1.0),
}


@dataclasses.dataclass(frozen=True)
class Moment:
    """The air at the start of a step and what acts during it; None is not known."""

    room: float | None  # °C
    heating: float | None  # share of the step the unit is asked to heat, 0..1
    outdoor: float | None  # °C
    sun: float | None  # W/m² on the room's facades
    water: float | None  # °C in the unit; None in every moment of a room without that sensor


@dataclasses.dataclass(frozen=True)
class State:
    """A room at one moment."""

    air: float  # °C
    mass: float  # °C of the walls
    emitter: float  # share of full heat that leaves the unit, 0..1
    unexplained: float  # °C/h that no drive explains


def advance(model: RoomModel, state: State, moment: Moment) -> State:
    """The room one step later; what acts during the step must be known."""
    if None in (moment.heating, moment.outdoor, moment.sun):
        raise ValueError(f"a drive is missing: {moment}")
    return State(*stepper(model)(state.air, state.mass, state.emitter, state.unexplained,
                                 moment.heating, moment.outdoor, moment.sun, moment.water))


def stepper(model):
    """The step of `advance` on plain numbers, for loops of many steps."""
    exchange, loss, ratio, sunny, base = model.exchange, model.loss, model.ratio, model.sun, model.base
    to_air, to_walls = TO_AIR * model.heat, TO_WALLS * model.heat
    answered = 1 - math.exp(-STEP_HOURS / model.lag)

    def step(air, mass, emitter, unexplained, heating, outdoor, sun, water):
        emitter += (heating - emitter) * answered
        push = emitter if water is None else emitter * (water - air) / WATER_SPAN
        flow, shine = exchange * (mass - air), sunny * sun
        return (air + STEP_HOURS * (flow + loss * (outdoor - air) + to_air * push + shine + base + unexplained),
                mass + STEP_HOURS * ratio * (to_walls * push + shine - flow), emitter, unexplained * UNEXPLAINED_KEPT)

    return step
