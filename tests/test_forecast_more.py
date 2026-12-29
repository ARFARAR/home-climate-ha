"""Promises of the forecast core that tests/test_forecast.py leaves open."""
import dataclasses
import datetime
import math
import unittest
import zoneinfo

import tests  # noqa: F401  (registers the integration's pure packages)
from home_climate.forecast import (STEP_HOURS, Facade, Held, Hour, NoForecast, Place, Point, backtest,
                                   facade_irradiance, plan, position, trajectory)
from home_climate.thermal import Model

UTC = datetime.timezone.utc
CLOCK = zoneinfo.ZoneInfo("Europe/Berlin")
BERLIN = Place(latitude=52.52, longitude=13.40)
FACADES = (Facade(azimuth=135.0, share=1.0),)
NIGHT = datetime.datetime(2027, 1, 15, 22, 0, tzinfo=UTC)
MORNING = datetime.datetime(2027, 1, 15, 8, 0, tzinfo=UTC)
HOUR = datetime.timedelta(hours=1)
STEP = datetime.timedelta(hours=STEP_HOURS)
STEPS_AN_HOUR = round(1 / STEP_HOURS)
NO_SUN = Model(loss=0.01, heat=1.5, sun=0.0, base=0.0, error=0.0)
WITH_SUN = dataclasses.replace(NO_SUN, sun=0.002)


def weather(start, hours, outdoor=5.0, cloud=100.0):
    return [Hour(start + hour * HOUR, outdoor, cloud) for hour in range(hours)]


class SunTest(unittest.TestCase):
    def test_the_summer_noon_is_in_the_south_at_its_height(self):
        # solstice: the height is 90 - latitude + 23.44; the solar noon at 13.40 E is 11:08 UTC
        elevation, azimuth = position(datetime.datetime(2027, 6, 21, 11, 8, tzinfo=UTC), BERLIN)
        self.assertAlmostEqual(elevation, 90 - 52.52 + 23.44, delta=0.1)
        self.assertAlmostEqual(azimuth, 180.0, delta=1.5)

    def test_the_afternoon_sun_is_in_the_west(self):
        self.assertGreater(position(datetime.datetime(2027, 6, 21, 17, 0, tzinfo=UTC), BERLIN)[1], 270.0)


class RadiationTest(unittest.TestCase):
    def facade(self, elevation, cloud, turned):
        """The formulas of Haurwitz and of Kasten and Czeplak, written out."""
        height, share = math.sin(math.radians(elevation)), cloud / 100
        total = 1098 * height * math.exp(-0.057 / height) * (1 - 0.75 * share ** 3.4)
        diffuse = total * (0.3 + 0.7 * share ** 2)
        direct = (total - diffuse) / height * math.cos(math.radians(elevation)) * math.cos(math.radians(turned))
        return max(0.0, direct) + diffuse / 2 + 0.2 * total / 2

    def test_the_values_are_those_of_the_formulas(self):
        for elevation, cloud, turned in ((30, 0, 0), (30, 60, 40), (12, 25, -70), (50, 90, 10), (20, 40, 150)):
            with self.subTest(elevation=elevation, cloud=cloud, turned=turned):
                self.assertAlmostEqual(facade_irradiance(elevation, 135.0 + turned, cloud, 135.0),
                                       self.facade(elevation, cloud, turned), places=6)

    def test_the_beam_fades_out_at_the_horizon(self):
        self.assertLess(facade_irradiance(0.001, 135.0, 0.0, 135.0), 0.01)

    def test_after_sunset_the_clouds_do_not_matter(self):
        self.assertEqual(facade_irradiance(-1.0, 250.0, None, 135.0), 0.0)


class TrajectoryTest(unittest.TestCase):
    def test_the_order_of_the_hours_does_not_matter(self):
        hours = [Hour(NIGHT + hour * HOUR, 5.0 - hour, 100.0) for hour in range(3)]
        idle = [0.0] * 3 * STEPS_AN_HOUR
        self.assertEqual(trajectory(NO_SUN, 22.0, NIGHT, len(idle), hours[::-1], idle, BERLIN, FACADES),
                         trajectory(NO_SUN, 22.0, NIGHT, len(idle), hours, idle, BERLIN, FACADES))

    def test_a_missing_hour_in_the_middle_is_no_forecast(self):
        hours = weather(NIGHT, 3)
        del hours[1]
        with self.assertRaises(NoForecast):
            trajectory(NO_SUN, 22.0, NIGHT, 3 * STEPS_AN_HOUR, hours, [0.0] * 3 * STEPS_AN_HOUR, BERLIN, FACADES)

    def test_the_weather_of_a_step_is_that_of_its_start(self):
        start = NIGHT + datetime.timedelta(minutes=50)  # the step reaches into the next hour
        hours = [Hour(NIGHT, 5.0, 100.0), Hour(NIGHT + HOUR, -20.0, 100.0)]
        [after] = trajectory(NO_SUN, 22.0, start, 1, hours, [0.0], BERLIN, FACADES)
        self.assertAlmostEqual(after, 22.0 - 0.01 * 17.0 * STEP_HOURS)

    def test_the_sun_is_taken_at_the_middle_of_the_step(self):
        [after] = trajectory(WITH_SUN, 22.0, MORNING, 1, weather(MORNING, 1, cloud=0.0), [0.0], BERLIN, FACADES)
        middle = facade_irradiance(*position(MORNING + STEP / 2, BERLIN), 0.0, 135.0)
        self.assertAlmostEqual(after, 22.0 + STEP_HOURS * (0.002 * middle - 0.01 * 17.0))

    def test_heating_shares_that_do_not_match_the_steps_are_refused(self):
        with self.assertRaises(ValueError):
            trajectory(NO_SUN, 22.0, NIGHT, 4, weather(NIGHT, 1), [0.0] * 3, BERLIN, FACADES)

    def test_a_naive_hour_is_refused(self):
        naive = [Hour(NIGHT.replace(tzinfo=None), 5.0, 100.0)]
        with self.assertRaises(ValueError):
            trajectory(NO_SUN, 22.0, NIGHT, 1, naive, [0.0], BERLIN, FACADES)


class PlanTest(unittest.TestCase):
    def test_a_naive_time_is_refused(self):
        for now, ready_at in ((NIGHT.replace(tzinfo=None), NIGHT + HOUR), (NIGHT, NIGHT.replace(tzinfo=None))):
            with self.subTest(now=now), self.assertRaises(ValueError):
                plan(NO_SUN, 22.0, now, ready_at, 23.0, weather(NIGHT, 2), BERLIN, FACADES)

    def test_a_heated_run_starts_from_the_room_the_thermostat_held(self):
        leaky = dataclasses.replace(NO_SUN, loss=0.05)
        hours, ready_at = weather(NIGHT, 8, outdoor=-10.0), NIGHT + 8 * HOUR
        held = plan(leaky, 18.5, NIGHT, ready_at, 18.2, hours, BERLIN, FACADES, hold=18.0)
        steps = [18.0]  # the heated run by hand; from the free room it would take longer
        while steps[-1] < 18.2:
            steps.append(max(18.0, steps[-1] + STEP_HOURS * (1.5 - 0.05 * (steps[-1] + 10.0))))
        self.assertEqual(ready_at - held.start, (len(steps) - 1) * STEP)

    def test_the_thermostat_holds_the_room_during_the_preheat_too(self):
        # four hours in which the unit loses to the frost, then a mild one: only from the held 18.0 it gets there
        leaky = dataclasses.replace(NO_SUN, loss=0.05)
        hours = weather(NIGHT, 4, outdoor=-20.0) + weather(NIGHT + 4 * HOUR, 1, outdoor=5.0)
        self.assertTrue(plan(leaky, 18.0, NIGHT, NIGHT + 5 * HOUR, 18.3, hours, BERLIN, FACADES, hold=18.0).reachable)

    def test_the_setpoint_in_force_at_a_step_s_start_holds_the_room(self):
        leaky = dataclasses.replace(NO_SUN, loss=0.05)
        held = [Held(NIGHT + 2 * HOUR, 18.0), Held(NIGHT, 23.0)]  # in any order
        rooms = trajectory(leaky, 21.0, NIGHT, 8 * STEPS_AN_HOUR, weather(NIGHT, 8, outdoor=-10.0),
                           [0.0] * 8 * STEPS_AN_HOUR, BERLIN, FACADES, hold=held)
        self.assertEqual(rooms[:2 * STEPS_AN_HOUR], [23.0] * 2 * STEPS_AN_HOUR)
        self.assertLess(rooms[2 * STEPS_AN_HOUR], 23.0)
        self.assertEqual(min(rooms), 18.0)

    def test_a_plan_made_by_day_is_the_one_made_when_the_night_starts(self):
        # the day setpoint holds the room until the night: what the day did before it does not matter
        leaky = dataclasses.replace(NO_SUN, loss=0.05)
        day, ready_at = NIGHT - 4 * HOUR, NIGHT + 8 * HOUR
        hours = weather(day, 12, outdoor=0.0)  # heated, the room settles at 30: the target is in reach
        by_day = plan(leaky, 21.0, day, ready_at, 23.0, hours, BERLIN, FACADES,
                      hold=[Held(day, 23.0), Held(NIGHT, 18.0)])
        at_night = plan(leaky, 23.0, NIGHT, ready_at, 23.0, hours, BERLIN, FACADES, hold=18.0)
        self.assertEqual((by_day.free, by_day.start, by_day.reachable), (at_night.free, at_night.start, True))
        self.assertLess(plan(leaky, 21.0, day, ready_at, 23.0, hours, BERLIN, FACADES, hold=18.0).start, by_day.start)

    def test_a_step_before_the_first_setpoint_is_refused(self):
        for run in (
                lambda hold: trajectory(NO_SUN, 22.0, NIGHT, 4, weather(NIGHT, 1), [0.0] * 4, BERLIN, FACADES,
                                        hold=hold),
                lambda hold: plan(NO_SUN, 22.0, NIGHT, NIGHT + HOUR, 23.0, weather(NIGHT, 1), BERLIN, FACADES,
                                  hold=hold)):
            for hold in ([], [Held(NIGHT + STEP, 18.0)]):
                with self.subTest(hold=hold), self.assertRaises(ValueError):
                    run(hold)

    def test_a_setpoint_at_a_naive_time_is_refused(self):
        with self.assertRaises(ValueError):
            plan(NO_SUN, 22.0, NIGHT, NIGHT + HOUR, 23.0, weather(NIGHT, 1), BERLIN, FACADES,
                 hold=[Held(NIGHT.replace(tzinfo=None), 18.0)])

    def test_the_night_of_a_clock_change_has_its_real_length(self):
        # 31 Oct 2027: 23:00 to 07:00 on the clock is nine hours
        now = datetime.datetime(2027, 10, 30, 23, 0, tzinfo=CLOCK)
        ready_at = datetime.datetime(2027, 10, 31, 7, 0, tzinfo=CLOCK)
        made = plan(NO_SUN, 23.0, now, ready_at, 23.0, weather(now.astimezone(UTC), 9), BERLIN, FACADES)
        self.assertAlmostEqual(made.free, 5.0 + 18.0 * math.exp(-0.01 * 9), delta=0.005)
        self.assertEqual(made.start.tzinfo, CLOCK)
        self.assertLess(made.start.astimezone(UTC), ready_at.astimezone(UTC))


class BacktestTest(unittest.TestCase):
    def trace(self, count, minutes=15, **changes):
        """A room that nothing acts on, at the outdoor temperature."""
        plain = Point(NIGHT, room=20.0, heating=False, outdoor=20.0, cloud=100.0)
        return [dataclasses.replace(plain, at=NIGHT + datetime.timedelta(minutes=minutes * index), **changes)
                for index in range(count)]

    def count(self, points, model=NO_SUN, horizon=1.0):
        return backtest(model, points, BERLIN, FACADES, (horizon,))[horizon].count

    def test_a_gap_in_any_value_drops_the_spans_that_touch_it(self):
        whole = self.trace(13)
        self.assertEqual(self.count(whole), 9)
        for field in ("room", "heating", "outdoor"):
            with self.subTest(field=field):
                holed = [*whole[:6], dataclasses.replace(whole[6], **{field: None}), *whole[7:]]
                # a drive acts during its step only, a room also ends the span that comes to it
                self.assertEqual(self.count(holed), 4 if field == "room" else 5)

    def test_an_unknown_cloud_cover_is_a_gap_for_a_model_with_sun_only(self):
        blind = self.trace(13, cloud=None)
        self.assertEqual(self.count(blind, WITH_SUN), 0)
        self.assertEqual(self.count(blind), 9)

    def test_a_time_nobody_recorded_is_a_gap(self):
        points = self.trace(13)
        self.assertEqual(self.count([*points[:5], *points[11:]]), 1)  # the first five are one span of an hour

    def test_points_between_the_steps_are_averaged(self):
        self.assertEqual(self.count(self.trace(37, minutes=5)), 9)

    def test_a_naive_point_is_refused(self):
        with self.assertRaises(ValueError):
            backtest(NO_SUN, [Point(NIGHT.replace(tzinfo=None), 20.0, False, 5.0, 0.0)], BERLIN, FACADES, (1.0,))

    def test_the_bias_keeps_its_sign_and_the_mean_does_not(self):
        points = [dataclasses.replace(point, room=20.0 + index % 2) for index, point in enumerate(self.trace(6))]
        still = dataclasses.replace(NO_SUN, loss=0.0)
        error = backtest(still, points, BERLIN, FACADES, (STEP_HOURS,))[STEP_HOURS]
        self.assertEqual((error.mean_abs, error.count), (1.0, 5))
        self.assertAlmostEqual(error.bias, -0.2)  # three rises, two falls


if __name__ == "__main__":
    unittest.main()
