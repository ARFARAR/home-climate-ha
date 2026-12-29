"""Promises of the thermal core: fit a room's model from history and predict with it."""
import random
import unittest

from home_climate.thermal import MIN_STEPS, Drive, Model, NotEnoughData, Step, fit, on_grid, predict
from tests.thermal_simulator import simulate

HOURS = 0.25  # the step of the tests, a quarter of an hour
ROOM = Model(loss=0.02, heat=0.9, sun=0.002, base=0.05, error=0.0)  # a plausible room
DAYS = 5
STEPS = int(DAYS * 24 / HOURS)


def weather(step: int) -> Drive:
    """Outdoor between 2 and 12 °C over the day, heating in blocks, sun on four morning hours."""
    hour = step * HOURS % 24
    return Drive(outdoor=7 + 5 * (1 if 10 <= hour < 18 else -1), heating=1.0 if step % 13 < 5 else 0.0,
                 sun=300.0 if 8 <= hour < 12 else 0.0)


class FitTest(unittest.TestCase):
    def test_the_coefficients_of_a_simulated_room_are_found(self):
        steps = simulate(ROOM, 21.0, [weather(i) for i in range(STEPS)], HOURS)
        model = fit(steps, HOURS)
        for name in ("loss", "heat", "sun", "base"):
            true = getattr(ROOM, name)
            self.assertAlmostEqual(getattr(model, name), true, delta=abs(true) * 0.01, msg=name)
        self.assertLess(model.error, 1e-6)

    def test_sensor_noise_moves_the_coefficients_only_a_little(self):
        noise = random.Random(84)
        steps = [Step(s.room + noise.gauss(0, 0.01), s.outdoor, s.heating, s.sun)
                 for s in simulate(ROOM, 21.0, [weather(i) for i in range(STEPS)], HOURS)]
        model = fit(steps, HOURS)
        self.assertAlmostEqual(model.heat, ROOM.heat, delta=ROOM.heat * 0.2)
        self.assertGreater(model.error, 0.005)

    def test_a_drive_that_never_varied_is_not_identified(self):
        drives = [Drive(weather(i).outdoor, 0.0, weather(i).sun) for i in range(STEPS)]  # the unit never heated
        model = fit(simulate(ROOM, 21.0, drives, HOURS), HOURS)
        self.assertIsNone(model.heat)
        self.assertAlmostEqual(model.loss, ROOM.loss, delta=ROOM.loss * 0.01)

    def test_too_little_history_fails_loud(self):
        steps = simulate(ROOM, 21.0, [weather(i) for i in range(MIN_STEPS - 1)], HOURS)
        with self.assertRaises(NotEnoughData):
            fit(steps, HOURS)

    def test_a_gap_drops_its_neighbours_and_nothing_else(self):
        steps = simulate(ROOM, 21.0, [weather(i) for i in range(STEPS)], HOURS)
        steps[100] = Step(None, steps[100].outdoor, steps[100].heating, steps[100].sun)
        model = fit(steps, HOURS)
        self.assertAlmostEqual(model.loss, ROOM.loss, delta=ROOM.loss * 0.01)


class PredictTest(unittest.TestCase):
    def test_prediction_repeats_the_simulator(self):
        drives = [weather(i) for i in range(24)]
        truth = simulate(ROOM, 22.0, drives + [weather(24)], HOURS)
        predicted = predict(ROOM, 22.0, drives, HOURS)
        self.assertEqual(len(predicted), len(drives))
        for step, value in enumerate(predicted):
            self.assertAlmostEqual(value, truth[step + 1].room, places=9)

    def test_an_effect_the_model_does_not_know_fails_loud(self):
        blind = Model(loss=0.02, heat=None, sun=0.002, base=0.05, error=0.0)
        with self.assertRaises(ValueError):
            predict(blind, 22.0, [Drive(5.0, 1.0, 0.0)], HOURS)
        self.assertEqual(len(predict(blind, 22.0, [Drive(5.0, 0.0, 0.0)], HOURS)), 1)


class GridTest(unittest.TestCase):
    def test_values_hold_until_the_next_point(self):
        points = [(0.5, 20.0), (1.5, 22.0)]  # hours, value
        self.assertEqual(on_grid(points, 0.0, 1.0, 3), [None, 21.0, 22.0])

    def test_a_point_inside_a_step_weighs_by_its_time(self):
        self.assertEqual(on_grid([(0.0, 0.0), (0.25, 1.0)], 0.0, 1.0, 1), [0.75])


if __name__ == "__main__":
    unittest.main()
