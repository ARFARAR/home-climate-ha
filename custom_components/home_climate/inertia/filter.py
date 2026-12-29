"""Where a room is now: the walls, the unit's heat and the unexplained, found from what the air did."""
from collections.abc import Sequence

from .model import HOUR_STEPS, STEP_HOURS, UNEXPLAINED_KEPT, Moment, RoomModel, State, stepper

HOLD_STEPS = HOUR_STEPS  # a drive missing this long still has its last value: weather and water move slower
WALLS_COLDER = 0.3  # °C the walls of a heated room are usually below its air, the first guess after a start
# Variances of the filter: what each part does in a step beyond the model, and the air's reading.
AIR_NOISE = 0.0009  # 0.03 °C, a draught
MASS_NOISE = 0.0001  # 0.01 °C, walls hardly do anything by themselves
UNEXPLAINED_NOISE = 0.0025  # 0.05 °C/h
READING_NOISE = 0.0025  # 0.05 °C, a sensor of tenths
FIRST_VARIANCES = 0.1, 0.5, 0.1  # of air, walls and unexplained at a start; the settled gains hardly depend on them
SETTLING_STEPS = 250  # after so many steps the gains of a usual room change by less than a hundredth

# An open window: the air falls faster than walls and weather cool it.
FALL = 0.5  # °C
FALL_STEPS = 3  # within 15 minutes
ROUNDING = 1e-6  # °C, what the difference of two readings in tenths may be off by
AFTER_HEAT_STEPS = HOUR_STEPS // 2  # so long the air falls to the walls by itself when a unit has stopped
SHUT_STEPS = HOUR_STEPS  # the walls have warmed the air again about an hour after its lowest reading
OPEN_STEPS = 3 * HOUR_STEPS  # longer is no airing but the way the room is


def follow(model: RoomModel, moments: Sequence[Moment]) -> State | None:
    """The room at the last moment; None when what acts on it is not known, or its air never was."""
    if not moments:
        return None
    last = track(model, [moment.room for moment in moments], held(moments), open_window(moments))[-1]
    return None if last is None else State(*last)


def open_window(moments: Sequence[Moment]) -> list[bool]:
    """Whether each moment is one of an open window or of the hour after its lowest air. A new fall within that hour
    prolongs it; after the longest time an hour without a fall must pass before the next one counts. The fall after a
    unit has stopped is none."""
    rooms = [moment.room for moment in moments]
    opened, fell = [], None  # the index of the last moment that was a fall
    began = lowest = lowest_at = heated_at = None
    for index, room in enumerate(rooms):
        heats = bool(moments[index].heating)
        heated_at = index if heats else heated_at
        fades = not heats and heated_at is not None and index - heated_at <= AFTER_HEAT_STEPS
        before = [other for other in rooms[max(0, index - FALL_STEPS):index] if other is not None]
        falls = not fades and room is not None and bool(before) and max(before) - room >= FALL - ROUNDING
        if began is not None and index - lowest_at > SHUT_STEPS:
            began = fell = None
        elif began is not None and index - began >= OPEN_STEPS:
            began = None
        anew = falls and (fell is None or index - fell > (SHUT_STEPS if began is None else 1))
        if anew and began is None:
            began = index
        if began is not None and room is not None and (anew or room <= lowest):
            lowest, lowest_at = room, index
        if falls:
            fell = index
        opened.append(began is not None)
    return opened


def held(moments):
    """(heating, outdoor, sun, water) of each moment, a short gap filled with the last value; None in a longer one."""
    watered = any(moment.water is not None for moment in moments)
    last, missing, drives = [None] * 4, [0] * 4, []
    for moment in moments:
        for which, value in enumerate((moment.heating, moment.outdoor, moment.sun, moment.water)):
            missing[which] = missing[which] + 1 if value is None else 0
            if value is not None or missing[which] > HOLD_STEPS:
                last[which] = value
        drives.append(None if None in (last if watered else last[:3]) else tuple(last))
    return drives


def track(model, rooms, drives, opened):
    """The state at each moment as plain numbers. It starts at the first known air, and anew after a None of the
    drives, where it is None. An open window moves the air only: it says nothing of the walls or the hours after it."""
    step, (to_air, to_mass, to_unexplained) = stepper(model), _gains(model)
    states, state, acted = [], None, None
    for room, drive, window in zip(rooms, drives, opened, strict=True):
        if drive is None:
            state = None
        elif state is None:
            state = None if room is None else (room, room - WALLS_COLDER, 0.0, 0.0)
        else:
            state = step(*state, *acted)
            if room is not None:
                air, mass, emitter, unexplained = state
                miss = room - air
                state = ((room, mass, emitter, unexplained) if window else
                         (air + to_air * miss, mass + to_mass * miss, emitter, unexplained + to_unexplained * miss))
        states.append(state)
        acted = drive
    return states


def _gains(model):
    """What share of a miss of the air goes to the air, the walls and the unexplained: the settled gains of a Kalman
    filter, written out for these three because a fit asks for them hundreds of times."""
    air_air, air_mass = 1 - STEP_HOURS * (model.exchange + model.loss), STEP_HOURS * model.exchange
    mass_air = STEP_HOURS * model.ratio * model.exchange
    mass_mass = 1 - mass_air
    aa, mm, uu = FIRST_VARIANCES  # the covariance of a(ir), m(ass) and u(nexplained)
    am = au = mu = 0.0
    for _ in range(SETTLING_STEPS):
        # One step ahead ...
        to_a = air_air * aa + air_mass * am + STEP_HOURS * au
        to_m = air_air * am + air_mass * mm + STEP_HOURS * mu
        to_u = air_air * au + air_mass * mu + STEP_HOURS * uu
        am_ahead = to_a * mass_air + to_m * mass_mass
        mm = mass_air * (mass_air * aa + 2 * mass_mass * am) + mass_mass * mass_mass * mm + MASS_NOISE
        mu = UNEXPLAINED_KEPT * (mass_air * au + mass_mass * mu)
        aa = to_a * air_air + to_m * air_mass + to_u * STEP_HOURS + AIR_NOISE
        am, au = am_ahead, UNEXPLAINED_KEPT * to_u
        uu = UNEXPLAINED_KEPT * UNEXPLAINED_KEPT * uu + UNEXPLAINED_NOISE
        # ... and what a reading of the air tells.
        to_air, to_mass, to_unexplained = (part / (aa + READING_NOISE) for part in (aa, am, au))
        mm, mu, uu = mm - to_mass * am, mu - to_mass * au, uu - to_unexplained * au
        aa, am, au = aa - to_air * aa, am - to_air * am, au - to_air * au
    return to_air, to_mass, to_unexplained
