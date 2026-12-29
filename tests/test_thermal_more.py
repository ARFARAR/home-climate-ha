"""Promises of the thermal core that `test_thermal.py` leaves open: each test catches a break no other test does."""
import dataclasses
import math
import unittest

from home_climate.thermal import MIN_STEPS, Drive, Model, NotEnoughData, Step, fit, on_grid, predict
from tests.test_thermal import HOURS, ROOM, STEPS, weather
from tests.thermal_simulator import simulate

GAP = 130  # a step whose drives are all non-zero: heating on, sun at 8:30, outdoor 2 °C
SPIKE = 0.5  # °C added to one reading of the room
SPIKE_AT = 200  # any step away from the ends


def history(drives=None, room=21.0):
    return simulate(ROOM, room, drives or [weather(i) for i in range(STEPS)], HOURS)


def without(step, field):
    return dataclasses.replace(step, **{field: None})


class FitMoreTest(unittest.TestCase):
    def test_min_steps_usable_steps_are_enough(self):
        model = fit(history([weather(i) for i in range(MIN_STEPS + 1)]), HOURS)
        self.assertEqual(model.steps, MIN_STEPS)
        self.assertAlmostEqual(model.loss, ROOM.loss, delta=ROOM.loss * 0.01)

    def test_usable_steps_are_counted_not_steps(self):
        steps = history([weather(i) for i in range(MIN_STEPS + 1)])
        steps[MIN_STEPS // 2] = without(steps[MIN_STEPS // 2], "room")
        with self.assertRaises(NotEnoughData):
            fit(steps, HOURS)

    def test_a_room_gap_drops_the_step_and_the_one_before(self):
        steps = history()
        steps[GAP] = without(steps[GAP], "room")
        self.assertEqual(fit(steps, HOURS).steps, STEPS - 1 - 2)

    def test_a_drive_gap_drops_its_step_and_is_never_read_as_zero(self):
        for field in ("outdoor", "heating", "sun"):
            steps = history()
            steps[GAP] = without(steps[GAP], field)
            model = fit(steps, HOURS)
            self.assertEqual(model.steps, STEPS - 1 - 1, msg=field)
            self.assertLess(model.error, 1e-6, msg=field)

    def test_a_sun_that_never_shone_is_not_identified(self):
        model = fit(history([Drive(weather(i).outdoor, weather(i).heating, 0.0) for i in range(STEPS)]), HOURS)
        self.assertIsNone(model.sun)
        self.assertAlmostEqual(model.heat, ROOM.heat, delta=ROOM.heat * 0.01)

    def test_an_outdoor_difference_that_never_varied_fails_loud(self):
        steps = [Step(20.0, 20.0, weather(i).heating, 0.0) for i in range(STEPS)]
        with self.assertRaises(NotEnoughData):
            fit(steps, HOURS)

    def test_a_constant_outdoor_still_identifies_the_loss(self):
        model = fit(history([Drive(5.0, weather(i).heating, weather(i).sun) for i in range(STEPS)]), HOURS)
        self.assertAlmostEqual(model.loss, ROOM.loss, delta=ROOM.loss * 0.01)

    def test_drives_that_move_together_fail_loud(self):
        drives = [Drive(weather(i).outdoor, weather(i).heating, 0.5 * weather(i).heating + 3) for i in range(STEPS)]
        with self.assertRaises(NotEnoughData):
            fit(history(drives), HOURS)

    def test_error_is_the_root_mean_square_in_degrees_per_step(self):
        steps = history()
        steps[SPIKE_AT] = dataclasses.replace(steps[SPIKE_AT], room=steps[SPIKE_AT].room + SPIKE)
        expected = SPIKE * math.sqrt(2 / (STEPS - 1))  # the spike's residual is +SPIKE and −SPIKE, once each
        self.assertAlmostEqual(fit(steps, HOURS).error, expected, delta=expected * 0.05)


class PredictMoreTest(unittest.TestCase):
    def test_a_sun_the_model_does_not_know_fails_loud(self):
        blind = Model(loss=ROOM.loss, heat=ROOM.heat, sun=None, base=ROOM.base, error=0.0)
        with self.assertRaises(ValueError):
            predict(blind, 22.0, [Drive(5.0, 0.0, 100.0)], HOURS)
        self.assertEqual(predict(blind, 22.0, [Drive(5.0, 1.0, 0.0)], HOURS),
                         predict(ROOM, 22.0, [Drive(5.0, 1.0, 0.0)], HOURS))


class GridMoreTest(unittest.TestCase):
    def test_unsorted_points_fail_loud(self):
        with self.assertRaises(ValueError):
            on_grid([(1.0, 20.0), (0.5, 21.0)], 0.0, 1.0, 2)

    def test_points_at_the_same_time_are_in_order_and_the_later_holds(self):
        self.assertEqual(on_grid([(0.0, 1.0), (0.0, 2.0)], 0.0, 1.0, 1), [2.0])

    def test_the_grid_starts_at_start_and_weighs_every_point_of_a_step(self):
        points = [(1.0, 4.0), (2.25, 8.0), (2.375, 16.0), (2.5, 0.0)]
        self.assertEqual(on_grid(points, 2.0, 0.5, 2), [8.0, 0.0])  # (4·0.25 + 8·0.125 + 16·0.125) / 0.5

    def test_a_value_none_is_a_gap_for_every_step_it_touches(self):
        self.assertEqual(on_grid([(0.0, 1.0), (1.5, None), (2.0, 3.0)], 0.0, 1.0, 3), [1.0, None, 3.0])


class SimulatorTest(unittest.TestCase):
    def test_the_simulator_needs_every_coefficient(self):
        with self.assertRaises(ValueError):
            simulate(Model(loss=0.02, heat=None, sun=0.002, base=0.05, error=0.0), 21.0, [weather(0)], HOURS)


if __name__ == "__main__":
    unittest.main()
