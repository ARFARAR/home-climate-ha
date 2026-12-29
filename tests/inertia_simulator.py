"""A room with walls and a slow unit whose numbers are known, living with a thermostat, five minutes at a time."""
import math
import random

from home_climate.inertia import Moment, RoomModel, State, advance

DAY_STEPS = 288
CONVECTOR = RoomModel(exchange=1.2, loss=0.12, ratio=0.12, sun=0.002, heat=5.0, lag=0.25, base=0.05)
RADIATOR = RoomModel(exchange=0.9, loss=0.10, ratio=0.12, sun=0.0015, heat=4.5, lag=0.8, base=0.0)
FLOOR = RoomModel(exchange=0.8, loss=0.10, ratio=0.10, sun=0.002, heat=4.5, lag=2.0, base=0.05)


def weather(days, seed=1):
    """(outdoor °C, sun W/m²) of each step."""
    rng, drift, cover, result = random.Random(seed), 0.0, 0.5, []
    for step in range(days * DAY_STEPS):
        hour = step / 12 % 24
        if step % 12 == 0:
            drift, cover = 0.97 * drift + rng.gauss(0, 0.6), min(1.0, max(0.0, cover + rng.gauss(0, 0.2)))
        result.append((1.0 + drift + 3.0 * math.sin((hour - 9) / 12 * math.pi),
                       max(0.0, math.sin((hour - 8) / 9 * math.pi)) * (hour < 17) * 350.0 * (1.1 - cover)))
    return result


def lived(model, days, seed=1, water=None, preheat=5.5, noise=0.03, opened=()):
    """The moments of `days` from midnight on and the true states at their starts. Day setpoint 22, from 23:00 to
    `preheat` 19. `water(hour)` is the water's temperature; `opened`: steps at which a window opens for ten minutes."""
    rng, state, on = random.Random(seed + 100), State(21.0, 20.5, 0.0, 0.0), False
    moments, states = [], []
    for step, (outdoor, sun) in enumerate(weather(days, seed)):
        hour = step / 12 % 24
        room = round(state.air + rng.gauss(0, noise), 1)
        setpoint = 22.0 if preheat <= hour < 23 else 19.0
        on = room <= setpoint - 0.2 or (on and room < setpoint)
        moment = Moment(room, float(on), outdoor, sun, None if water is None else water(hour))
        moments.append(moment)
        states.append(state)
        state = advance(model, state, moment)
        if any(at <= step < at + 2 for at in opened):
            state = State(state.air - 0.9, state.mass, state.emitter, 0.0)
    return moments, states
