"""The forecast core: the sun, the radiation on a facade, a room's trajectory, the preheat plan, the backtest."""
import dataclasses
import datetime
import math
import unittest

import tests  # noqa: F401  (registers the integration's pure packages)
from home_climate.forecast import (STEP_HOURS, Facade, Hour, NoForecast, Place, Point, backtest, facade_irradiance,
                                   plan, position, trajectory)
from home_climate.thermal import Model

UTC = datetime.timezone.utc
BERLIN = Place(latitude=52.52, longitude=13.40)
SOUTH_EAST, NORTH_EAST, NORTH_WEST = 135.0, 45.0, 315.0
BEDROOM = (Facade(azimuth=SOUTH_EAST, share=1.0),)
NIGHT = datetime.datetime(2027, 1, 15, 22, 0, tzinfo=UTC)  # 23:00 local: the sun is down for the next 8 hours
MORNING = datetime.datetime(2027, 1, 15, 8, 0, tzinfo=UTC)  # 09:00 local: the sun is up and in the south-east
STEP = datetime.timedelta(hours=STEP_HOURS)
NO_SUN = Model(loss=0.01, heat=1.5, sun=0.0, base=0.0, error=0.0)
WITH_SUN = dataclasses.replace(NO_SUN, sun=0.002)


def weather(start, hours, outdoor=5.0, cloud=100.0):
    return [Hour(at=start + datetime.timedelta(hours=hour), outdoor=outdoor, cloud=cloud) for hour in range(hours)]


def steps_of(hours):
    return round(hours / STEP_HOURS)


class SunTest(unittest.TestCase):
    # The expected angles are those of astral 2.2, the library behind Home Assistant's `sun.sun`, without refraction;
    # the formulas of NOAA's solar calculator give the same to 0.01°.

    def test_the_position_matches_home_assistant_before_dawn(self):
        elevation, azimuth = position(datetime.datetime(2027, 1, 15, 4, 30, tzinfo=UTC), BERLIN)
        self.assertAlmostEqual(elevation, -23.50, delta=0.05)
        self.assertAlmostEqual(azimuth, 94.59, delta=0.05)

    def test_the_position_matches_home_assistant_after_noon(self):
        elevation, azimuth = position(datetime.datetime(2027, 1, 15, 12, 30, tzinfo=UTC), BERLIN)
        self.assertAlmostEqual(elevation, 14.61, delta=0.05)
        self.assertAlmostEqual(azimuth, 197.88, delta=0.05)

    def test_another_time_zone_is_the_same_moment(self):
        local = datetime.timezone(datetime.timedelta(hours=1))
        there = position(datetime.datetime(2027, 1, 15, 13, 30, tzinfo=local), BERLIN)
        here = position(datetime.datetime(2027, 1, 15, 12, 30, tzinfo=UTC), BERLIN)
        self.assertAlmostEqual(there[0], here[0], places=6)
        self.assertAlmostEqual(there[1], here[1], places=6)

    def test_a_naive_time_is_refused(self):
        with self.assertRaises(ValueError):
            position(datetime.datetime(2027, 1, 15, 12, 0), BERLIN)


class FacadeIrradianceTest(unittest.TestCase):
    def test_no_sun_below_the_horizon(self):
        self.assertEqual(facade_irradiance(-5.0, 100.0, 0.0, SOUTH_EAST), 0.0)
        self.assertEqual(facade_irradiance(0.0, 100.0, 0.0, SOUTH_EAST), 0.0)

    def test_a_clear_sky_on_a_facade_that_faces_the_sun(self):
        # Haurwitz at 30°: 490 W/m² global; a third diffuse; the direct beam hits the wall at 30° — about 700
        value = facade_irradiance(30.0, SOUTH_EAST, 0.0, SOUTH_EAST)
        self.assertGreater(value, 600.0)
        self.assertLess(value, 800.0)

    def test_a_facade_turned_away_gets_only_the_sky_and_the_ground(self):
        facing = facade_irradiance(30.0, SOUTH_EAST, 0.0, SOUTH_EAST)
        away = facade_irradiance(30.0, SOUTH_EAST, 0.0, NORTH_WEST)
        self.assertGreater(away, 0.0)
        self.assertLess(away, facing / 3)

    def test_a_beam_along_the_wall_adds_nothing(self):
        along = facade_irradiance(30.0, SOUTH_EAST, 0.0, NORTH_EAST)  # 90° to the facade's normal
        away = facade_irradiance(30.0, SOUTH_EAST, 0.0, NORTH_WEST)
        self.assertAlmostEqual(along, away, places=6)

    def test_an_overcast_sky_is_dimmer_and_the_same_on_every_facade(self):
        clear = facade_irradiance(30.0, SOUTH_EAST, 0.0, SOUTH_EAST)
        overcast = facade_irradiance(30.0, SOUTH_EAST, 100.0, SOUTH_EAST)
        self.assertLess(overcast, clear / 3)
        self.assertGreater(overcast, 0.0)
        self.assertAlmostEqual(overcast, facade_irradiance(30.0, SOUTH_EAST, 100.0, NORTH_WEST), places=6)

    def test_more_cloud_is_never_brighter_on_the_sunny_side(self):
        values = [facade_irradiance(30.0, SOUTH_EAST, cloud, SOUTH_EAST) for cloud in range(0, 101, 10)]
        self.assertEqual(values, sorted(values, reverse=True))

    def test_an_unknown_cloud_cover_is_unknown(self):
        self.assertIsNone(facade_irradiance(30.0, SOUTH_EAST, None, SOUTH_EAST))


class TrajectoryTest(unittest.TestCase):
    def test_a_room_left_alone_cools_toward_the_outdoor_air(self):
        temperatures = trajectory(NO_SUN, 23.0, NIGHT, steps_of(8), weather(NIGHT, 8), [0.0] * steps_of(8),
                                  BERLIN, BEDROOM)
        self.assertEqual(len(temperatures), steps_of(8))
        self.assertAlmostEqual(temperatures[-1], 5.0 + 18.0 * math.exp(-0.01 * 8), delta=0.02)
        self.assertEqual(temperatures, sorted(temperatures, reverse=True))

    def test_heating_adds_its_rate(self):
        cold = trajectory(NO_SUN, 23.0, NIGHT, steps_of(2), weather(NIGHT, 2), [0.0] * steps_of(2), BERLIN, BEDROOM)
        warm = trajectory(NO_SUN, 23.0, NIGHT, steps_of(2), weather(NIGHT, 2), [1.0] * steps_of(2), BERLIN, BEDROOM)
        self.assertAlmostEqual(warm[-1] - cold[-1], 1.5 * 2, delta=0.05)

    def test_the_weather_of_each_hour_is_used(self):
        mild = weather(NIGHT, 4, outdoor=5.0)
        frost = mild[:2] + weather(NIGHT + datetime.timedelta(hours=2), 2, outdoor=-15.0)
        idle = [0.0] * steps_of(4)
        first = trajectory(NO_SUN, 23.0, NIGHT, steps_of(4), mild, idle, BERLIN, BEDROOM)
        second = trajectory(NO_SUN, 23.0, NIGHT, steps_of(4), frost, idle, BERLIN, BEDROOM)
        self.assertEqual(first[:steps_of(2)], second[:steps_of(2)])
        self.assertLess(second[-1], first[-1] - 0.3)

    def test_the_night_thermostat_holds_the_room(self):
        leaky = dataclasses.replace(NO_SUN, loss=0.05)
        temperatures = trajectory(leaky, 18.5, NIGHT, steps_of(8), weather(NIGHT, 8, outdoor=-10.0),
                                  [0.0] * steps_of(8), BERLIN, BEDROOM, hold=18.0)
        self.assertEqual(min(temperatures), 18.0)
        self.assertEqual(temperatures[-1], 18.0)

    def test_the_sun_warms_the_facade_it_shines_on(self):
        idle = [0.0] * steps_of(3)
        clear = weather(MORNING, 3, cloud=0.0)
        sunny = trajectory(WITH_SUN, 22.0, MORNING, steps_of(3), clear, idle, BERLIN, BEDROOM)
        shaded = trajectory(WITH_SUN, 22.0, MORNING, steps_of(3), clear, idle, BERLIN, (Facade(NORTH_WEST, 1.0),))
        overcast = trajectory(WITH_SUN, 22.0, MORNING, steps_of(3), weather(MORNING, 3, cloud=100.0), idle, BERLIN,
                              BEDROOM)
        self.assertGreater(sunny[-1], shaded[-1] + 0.5)
        self.assertGreater(sunny[-1], overcast[-1] + 0.5)

    def test_facades_count_by_their_shares(self):
        idle = [0.0] * steps_of(3)
        clear = weather(MORNING, 3, cloud=0.0)

        def end(*facades):
            return trajectory(WITH_SUN, 22.0, MORNING, steps_of(3), clear, idle, BERLIN, facades)[-1]

        both = end(Facade(SOUTH_EAST, 0.5), Facade(NORTH_WEST, 0.5))
        self.assertAlmostEqual(both, (end(Facade(SOUTH_EAST, 1.0)) + end(Facade(NORTH_WEST, 1.0))) / 2, delta=0.01)

    def test_weather_that_ends_too_early_is_no_forecast(self):
        with self.assertRaises(NoForecast):
            trajectory(NO_SUN, 23.0, NIGHT, steps_of(8), weather(NIGHT, 7), [0.0] * steps_of(8), BERLIN, BEDROOM)

    def test_weather_that_starts_too_late_is_no_forecast(self):
        late = weather(NIGHT + datetime.timedelta(hours=1), 8)
        with self.assertRaises(NoForecast):
            trajectory(NO_SUN, 23.0, NIGHT, steps_of(2), late, [0.0] * steps_of(2), BERLIN, BEDROOM)

    def test_an_hour_without_cloud_cover_is_no_forecast_for_a_model_with_sun(self):
        blind = weather(MORNING, 3, cloud=None)
        with self.assertRaises(NoForecast):
            trajectory(WITH_SUN, 22.0, MORNING, steps_of(3), blind, [0.0] * steps_of(3), BERLIN, BEDROOM)

    def test_a_model_without_sun_needs_no_cloud_cover(self):
        blind = weather(NIGHT, 2, cloud=None)
        self.assertEqual(len(trajectory(NO_SUN, 22.0, NIGHT, steps_of(2), blind, [0.0] * steps_of(2), BERLIN, BEDROOM)),
                         steps_of(2))

    def test_a_naive_start_is_refused(self):
        with self.assertRaises(ValueError):
            trajectory(NO_SUN, 23.0, NIGHT.replace(tzinfo=None), 4, weather(NIGHT, 2), [0.0] * 4, BERLIN, BEDROOM)


class PlanTest(unittest.TestCase):
    READY = NIGHT + datetime.timedelta(hours=8)

    def make(self, target, room=23.0, model=NO_SUN, outdoor=5.0, hold=None):
        return plan(model, room, NIGHT, self.READY, target, weather(NIGHT, 8, outdoor=outdoor), BERLIN, BEDROOM,
                    hold=hold)

    def reached(self, start, room=23.0):
        count = steps_of(8)
        idle = round((start - NIGHT) / STEP)
        heating = [0.0] * idle + [1.0] * (count - idle)
        return trajectory(NO_SUN, room, NIGHT, count, weather(NIGHT, 8), heating, BERLIN, BEDROOM)[-1]

    def test_a_room_that_stays_warm_needs_no_preheat(self):
        result = self.make(target=21.0)
        self.assertFalse(result.needed)
        self.assertIsNone(result.start)
        self.assertTrue(result.reachable)
        self.assertAlmostEqual(result.free, 5.0 + 18.0 * math.exp(-0.08), delta=0.02)

    def test_the_start_is_the_latest_step_that_still_reaches_the_target(self):
        result = self.make(target=23.0)
        self.assertTrue(result.needed)
        self.assertTrue(result.reachable)
        self.assertEqual((result.start - NIGHT) % STEP, datetime.timedelta(0))
        self.assertGreater(result.start, NIGHT)
        self.assertLess(result.start, self.READY)
        self.assertGreaterEqual(self.reached(result.start), 23.0)
        self.assertLess(self.reached(result.start + STEP), 23.0)

    def test_a_colder_night_starts_earlier(self):
        self.assertLess(self.make(target=23.0, outdoor=-10.0).start, self.make(target=23.0, outdoor=5.0).start)

    def test_a_target_out_of_reach_starts_now_and_says_so(self):
        result = self.make(target=40.0)
        self.assertTrue(result.needed)
        self.assertFalse(result.reachable)
        self.assertEqual(result.start, NIGHT)

    def test_the_free_run_counts_the_night_thermostat(self):
        leaky = dataclasses.replace(NO_SUN, loss=0.05)
        self.assertEqual(self.make(target=23.0, room=18.5, model=leaky, outdoor=-10.0, hold=18.0).free, 18.0)

    def test_a_moment_that_has_passed_is_refused(self):
        with self.assertRaises(ValueError):
            plan(NO_SUN, 23.0, NIGHT, NIGHT, 23.0, weather(NIGHT, 8), BERLIN, BEDROOM)

    def test_a_forecast_that_ends_before_the_moment_is_no_forecast(self):
        with self.assertRaises(NoForecast):
            plan(NO_SUN, 23.0, NIGHT, self.READY, 23.0, weather(NIGHT, 6), BERLIN, BEDROOM)


class BacktestTest(unittest.TestCase):
    HOURS = 12

    def trace(self, model, gap_at=None):
        """A trace the model itself produced: heating in the fourth and the ninth hour, the air colder every hour."""
        count = steps_of(self.HOURS)
        hours = [Hour(at=NIGHT + datetime.timedelta(hours=hour), outdoor=6.0 - hour / 2, cloud=100.0)
                 for hour in range(self.HOURS)]
        heating = [1.0 if step // steps_of(1) in (3, 8) else 0.0 for step in range(count)]
        rooms = [22.0] + trajectory(model, 22.0, NIGHT, count, hours, heating, BERLIN, BEDROOM)
        return [Point(at=NIGHT + step * STEP, room=None if step == gap_at else rooms[step],
                      heating=heating[step] > 0 if step < count else False,
                      outdoor=hours[min(step // steps_of(1), self.HOURS - 1)].outdoor, cloud=100.0)
                for step in range(count + 1)]

    def test_the_model_that_made_the_trace_has_no_error(self):
        errors = backtest(NO_SUN, self.trace(NO_SUN), BERLIN, BEDROOM, (1.0, 3.0, 6.0))
        self.assertEqual(sorted(errors), [1.0, 3.0, 6.0])
        for horizon, error in errors.items():
            self.assertAlmostEqual(error.mean_abs, 0.0, delta=0.001, msg=horizon)
            self.assertAlmostEqual(error.bias, 0.0, delta=0.001, msg=horizon)
        self.assertEqual(errors[1.0].count, steps_of(self.HOURS - 1) + 1)
        self.assertEqual(errors[6.0].count, steps_of(self.HOURS - 6) + 1)

    def test_a_room_that_gains_more_than_the_model_says_shows_as_a_bias(self):
        warmer = dataclasses.replace(NO_SUN, base=0.2)
        error = backtest(NO_SUN, self.trace(warmer), BERLIN, BEDROOM, (3.0,))[3.0]
        self.assertAlmostEqual(error.bias, -0.6, delta=0.05)  # predicted minus recorded
        self.assertAlmostEqual(error.mean_abs, 0.6, delta=0.05)

    def test_a_span_that_touches_a_gap_is_not_counted(self):
        whole = backtest(NO_SUN, self.trace(NO_SUN), BERLIN, BEDROOM, (1.0,))[1.0]
        holed = backtest(NO_SUN, self.trace(NO_SUN, gap_at=steps_of(6)), BERLIN, BEDROOM, (1.0,))[1.0]
        self.assertLess(holed.count, whole.count)
        self.assertGreater(holed.count, 0)
        self.assertAlmostEqual(holed.mean_abs, 0.0, delta=0.001)

    def test_a_trace_shorter_than_the_horizon_gives_no_numbers(self):
        error = backtest(NO_SUN, self.trace(NO_SUN)[:steps_of(2)], BERLIN, BEDROOM, (6.0,))[6.0]
        self.assertEqual(error.count, 0)
        self.assertIsNone(error.mean_abs)
        self.assertIsNone(error.bias)

    def test_an_empty_trace_gives_no_numbers(self):
        self.assertEqual(backtest(NO_SUN, [], BERLIN, BEDROOM, (1.0,))[1.0].count, 0)


if __name__ == "__main__":
    unittest.main()
