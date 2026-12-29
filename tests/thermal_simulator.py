"""Simulator of the `thermal` core: a room's history produced from known coefficients.

It steps the model forward on its own (forward Euler, the rule the core fits and predicts with) and does not call
the core, so the tests compare the core with an independent copy of the rule.
"""
from home_climate.thermal import Step


def simulate(model, room, drives, hours):
    """One Step per drive; `Step.room` is the temperature at the start of the step, the first one is `room`."""
    if None in (model.loss, model.heat, model.sun, model.base):
        raise ValueError("the simulator needs every coefficient of the model")
    steps = []
    for drive in drives:
        steps.append(Step(room, drive.outdoor, drive.heating, drive.sun))
        room += hours * (model.loss * (drive.outdoor - room) + model.heat * drive.heating
                         + model.sun * drive.sun + model.base)
    return steps
