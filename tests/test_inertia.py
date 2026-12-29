"""What the model with inertia promises: its physics, its learning, its plans and its exam."""
import dataclasses
import datetime
import importlib
import json
import math
import unittest
from unittest import mock

import tests  # noqa: F401  (registers the integration's pure packages)
from home_climate.inertia import (
    LIMITS, STEP_HOURS, History, Miss, Moment, NotEnoughHistory, RoomModel, State, advance, follow, learn, lesson,
    misses, open_window, plan)
from tests.inertia_simulator import CONVECTOR, DAY_STEPS, FLOOR, RADIATOR, lived, weather

UTC = datetime.UTC
CALM = Moment(room=20.0, heating=0.0, outdoor=20.0, sun=0.0, water=None)
STILL = RoomModel(exchange=1.0, loss=0.1, ratio=0.1, sun=0.0, heat=6.0, lag=0.5, base=0.0)
HOUR = round(1 / STEP_HOURS)
SIX_HOURS = 6 * HOUR
LESSON = importlib.import_module("home_climate.inertia.lesson")  # the package has a function of this name


def run(model, state, moments):
    for moment in moments:
        state = advance(model, state, moment)
    return state


def without(moments, steps, **fields):
    return [dataclasses.replace(moment, **fields) if index in steps else moment
            for index, moment in enumerate(moments)]


class AdvanceTest(unittest.TestCase):
    def test_a_room_as_warm_as_all_around_it_stays(self):
        state = run(STILL, State(20.0, 20.0, 0.0, 0.0), [CALM] * 100)
        self.assertAlmostEqual(state.air, 20.0)
        self.assertAlmostEqual(state.mass, 20.0)

    def test_one_step_by_hand(self):
        # air: 1·(19−20) + 0.1·(0−20) + 0.8·6·e + 0.002·100 + 0.05 + 0.3 with e = 1 − exp(−(1/12)/0.5) = 0.15352
        # mass: 0.1·(1·(20−19) + 0.2·6·e + 0.002·100)
        model = dataclasses.replace(STILL, sun=0.002, base=0.05)
        state = advance(model, State(20.0, 19.0, 0.0, 0.3), Moment(20.0, 1.0, 0.0, 100.0, None))
        self.assertAlmostEqual(state.emitter, 0.153518, places=5)
        self.assertAlmostEqual(state.air, 20.0 + (-1.0 - 2.0 + 0.736887 + 0.2 + 0.05 + 0.3) / 12, places=5)
        self.assertAlmostEqual(state.mass, 19.0 + 0.1 * (1.0 + 0.184222 + 0.2) / 12, places=5)
        self.assertAlmostEqual(state.unexplained, 0.3 * math.exp(-1 / 12), places=6)

    def test_warmer_water_heats_more_and_no_water_sensor_is_the_usual_one(self):
        def warmed(water):
            return advance(STILL, State(20.0, 20.0, 1.0, 0.0), dataclasses.replace(CALM, heating=1.0, water=water)).air
        self.assertAlmostEqual(warmed(40.0), warmed(None))
        self.assertAlmostEqual(warmed(50.0) - 20.0, 1.5 * (warmed(40.0) - 20.0))

    def test_a_unit_goes_on_warming_after_it_is_off(self):
        off = run(FLOOR, State(20.0, 20.0, 1.0, 0.0), [CALM] * HOUR)
        self.assertGreater(off.air, 20.5)
        self.assertAlmostEqual(off.emitter, math.exp(-1 / FLOOR.lag), places=6)

    def test_quick_warmth_falls_back_to_the_walls(self):
        after = run(STILL, State(23.0, 20.0, 0.0, 0.0), [CALM] * 2 * HOUR)
        self.assertLess(after.air, 21.0)
        self.assertGreater(after.mass, 20.1)


class FollowTest(unittest.TestCase):
    def test_the_walls_are_found_without_a_sensor(self):
        moments, states = lived(RADIATOR, 4)
        found = follow(RADIATOR, moments[:3 * DAY_STEPS + 1])
        self.assertAlmostEqual(found.mass, states[3 * DAY_STEPS].mass, delta=0.3)
        self.assertAlmostEqual(found.air, states[3 * DAY_STEPS].air, delta=0.1)

    def test_a_silent_air_sensor_does_not_stop_the_filter(self):
        moments, states = lived(RADIATOR, 4)
        silent = without(moments, range(3 * DAY_STEPS - 2 * HOUR, 3 * DAY_STEPS + 1), room=None)
        self.assertAlmostEqual(follow(RADIATOR, silent[:3 * DAY_STEPS + 1]).air, states[3 * DAY_STEPS].air, delta=0.4)

    def test_a_short_gap_of_a_drive_holds_its_last_value_and_a_long_one_starts_anew(self):
        moments, _ = lived(CONVECTOR, 3)
        end = 2 * DAY_STEPS
        for field in ("heating", "outdoor", "sun"):
            with self.subTest(field=field):
                short = without(moments, range(end - HOUR, end), **{field: None})
                self.assertAlmostEqual(follow(CONVECTOR, short[:end]).air, moments[end - 1].room, delta=0.6)
                long = without(moments, range(end - HOUR - 1, end), **{field: None})
                self.assertIsNone(follow(CONVECTOR, long[:end]))
        self.assertIsNone(follow(CONVECTOR, []))

    def test_what_was_before_a_long_gap_does_not_count(self):
        moments, _ = lived(CONVECTOR, 3)
        gap = without(moments, range(DAY_STEPS, DAY_STEPS + 3 * HOUR), outdoor=None)
        other = [dataclasses.replace(moment, room=5.0) for moment in gap[:DAY_STEPS]] + gap[DAY_STEPS:]
        self.assertEqual(follow(CONVECTOR, gap), follow(CONVECTOR, other))


class WindowTest(unittest.TestCase):
    def test_a_sudden_fall_is_an_open_window_and_an_hour_after_it(self):
        fallen = dataclasses.replace(CALM, room=19.4)
        moments = [CALM] * 40 + [fallen] * 3 + [CALM] * 40
        opened = open_window(moments)
        self.assertEqual((opened[39], opened[40], opened[40 + HOUR], opened[60]), (False, True, True, False))

    def test_a_slow_fall_is_none(self):
        falling = [dataclasses.replace(CALM, room=22.0 - 0.1 * step) for step in range(40)]  # 1.2 °C in an hour
        self.assertFalse(any(open_window(falling)))
        self.assertFalse(any(open_window([dataclasses.replace(CALM, room=None)] * 5)))

    def test_the_fall_after_a_unit_stops_is_none(self):
        warm, fallen = dataclasses.replace(CALM, heating=1.0), dataclasses.replace(CALM, room=19.4)
        self.assertFalse(any(open_window([warm] * 40 + [CALM] + [fallen] * 20)))
        self.assertTrue(open_window([warm] * 40 + [CALM] * 6 + [fallen] * 20)[46])  # more than half an hour after
        self.assertTrue(open_window([warm] * 40 + [dataclasses.replace(warm, room=19.4)] * 5)[40])  # while it heats

    def test_it_ends_after_three_hours_at_most(self):
        falling = [dataclasses.replace(CALM, room=22.0 - 0.3 * step) for step in range(60)]
        self.assertFalse(open_window(falling)[3 * HOUR + 4])


class LearnTest(unittest.TestCase):
    def test_a_learned_model_predicts_days_it_has_not_seen(self):
        for name, truth in (("convector", CONVECTOR), ("radiator", RADIATOR), ("floor", FLOOR)):
            with self.subTest(unit=name):
                moments, _ = lived(truth, 13)
                learned = learn(moments[:10 * DAY_STEPS])
                miss = misses(learned, moments, 10 * DAY_STEPS)
                self.assertGreater(miss.count, 48)
                self.assertLess(miss.mean_abs, 0.2)

    def test_the_water_is_learned_with_the_room(self):
        def water(hour):
            return 45.0 if hour < 7 else 33.0
        moments, _ = lived(CONVECTOR, 13, water=water)
        self.assertLess(misses(learn(moments[:10 * DAY_STEPS]), moments, 10 * DAY_STEPS).mean_abs, 0.2)

    def test_every_number_stays_inside_its_limits(self):
        nonsense = [dataclasses.replace(moment, room=20.0 + index % 7) for index, moment in
                    enumerate(lived(CONVECTOR, 5)[0])]
        learned = learn(nonsense)
        for field, (low, high) in LIMITS.items():
            with self.subTest(field=field):
                self.assertTrue(low <= getattr(learned, field) <= high)

    def test_open_windows_teach_nothing(self):
        steps = [day * DAY_STEPS + hour * HOUR for day in range(10) for hour in (9, 14, 20)]
        moments, _ = lived(CONVECTOR, 10, opened=steps)
        clean, _ = lived(CONVECTOR, 13, seed=5)
        self.assertLess(misses(learn(moments), clean, 10 * DAY_STEPS).mean_abs, 0.3)

    def test_too_little_is_refused(self):
        moments, _ = lived(CONVECTOR, 6)
        idle = [dataclasses.replace(moment, heating=0.0) for moment in moments]
        always = [dataclasses.replace(moment, heating=1.0) for moment in moments]
        gaps = without(moments, range(2 * DAY_STEPS, 6 * DAY_STEPS), outdoor=None)
        for name, history in (("two days", moments[:2 * DAY_STEPS]), ("never heated", idle), ("always heated", always),
                              ("mostly gaps", gaps), ("nothing", [])):
            with self.subTest(history=name), self.assertRaises(NotEnoughHistory):
                learn(history)


class MissesTest(unittest.TestCase):
    def test_the_true_model_hardly_misses_and_a_wrong_one_does(self):
        moments, _ = lived(RADIATOR, 6)
        cold = dataclasses.replace(RADIATOR, heat=RADIATOR.heat / 2)
        self.assertLess(misses(RADIATOR, moments, 4 * DAY_STEPS).mean_abs, 0.15)
        wrong = misses(cold, moments, 4 * DAY_STEPS)
        self.assertGreater(wrong.mean_abs, 0.3)
        self.assertLess(wrong.bias, 0)  # predicted minus recorded

    def test_without_a_run_there_is_no_number(self):
        moments, _ = lived(RADIATOR, 2)
        silent = without(moments, range(len(moments)), room=None)
        for name, history in (("short", moments[:SIX_HOURS]), ("silent", silent)):
            with self.subTest(history=name):
                miss = misses(RADIATOR, history, 0)
                self.assertEqual((miss.mean_abs, miss.bias, miss.count), (None, None, 0))


class PlanTest(unittest.TestCase):
    NOW = datetime.datetime(2027, 1, 15, 23, tzinfo=UTC)
    READY = NOW + datetime.timedelta(hours=8)
    STEPS = 8 * HOUR

    def ask(self, model, state=State(22.0, 21.5, 0.0, 0.0), outdoor=-3.0, target=22.0, night=19.0):
        drives = [Moment(None, None, outdoor, 0.0, None)] * self.STEPS
        return plan(model, state, self.NOW, self.READY, target, drives, [night] * self.STEPS)

    def warmed(self, model, start, state=State(22.0, 21.5, 0.0, 0.0), outdoor=-3.0, night=19.0):
        """The air at 07:00 in the same model when the heating starts at `start`."""
        for step in range(self.STEPS):
            at = self.NOW + step * datetime.timedelta(hours=STEP_HOURS)
            state = advance(model, state, Moment(None, float(at >= start or state.air < night), outdoor, 0.0, None))
        return state.air

    def test_the_start_is_the_latest_quarter_that_is_early_enough(self):
        quarter = datetime.timedelta(minutes=15)
        starts = []
        for model in (CONVECTOR, RADIATOR, FLOOR):
            with self.subTest(model=model):
                made = self.ask(model)
                self.assertTrue(made.needed and made.reachable)
                self.assertGreaterEqual(self.warmed(model, made.start), 22.0)
                self.assertLess(self.warmed(model, made.start + quarter), 22.0)
                starts.append(made.start)
        self.assertGreater(starts[1], starts[2])  # the slower unit starts earlier

    def test_a_room_that_stays_warm_needs_nothing(self):
        made = self.ask(CONVECTOR, outdoor=25.0)
        self.assertEqual((made.needed, made.start, made.reachable), (False, None, True))

    def test_what_cannot_be_reached_starts_now_and_says_so(self):
        made = self.ask(dataclasses.replace(CONVECTOR, heat=1.0), outdoor=-25.0)
        self.assertEqual((made.needed, made.start, made.reachable), (True, self.NOW, False))

    def test_a_thermostat_warms_the_room_and_does_not_lift_it(self):
        cold = State(17.0, 17.0, 0.0, 0.0)
        drives = [Moment(None, None, -3.0, 0.0, None)] * HOUR
        made = plan(FLOOR, cold, self.NOW, self.NOW + datetime.timedelta(hours=1), 22.0, drives, [19.0] * HOUR)
        self.assertLess(made.free, 18.5)

    def test_drives_that_do_not_cover_the_time_are_refused(self):
        with self.assertRaises(ValueError):
            plan(FLOOR, State(20.0, 20.0, 0.0, 0.0), self.NOW, self.READY, 22.0, [CALM] * 3, [19.0] * 3)
        with self.assertRaises(ValueError):
            plan(FLOOR, State(20.0, 20.0, 0.0, 0.0), self.READY, self.NOW, 22.0, [], [])


class LessonTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.moments, _ = lived(CONVECTOR, 10)

    def test_the_first_lesson_gives_a_usable_model(self):
        done = lesson(self.moments, None, rival=None)
        self.assertTrue(done.taken and done.usable)
        self.assertLess(done.error, 0.3)
        self.assertIsNone(done.reason)

    def test_a_better_known_model_stays(self):
        spoiled = [dataclasses.replace(moment, room=None if moment.room is None else moment.room + (index // 50) % 3)
                   for index, moment in enumerate(self.moments[:8 * DAY_STEPS])] + self.moments[8 * DAY_STEPS:]
        done = lesson(spoiled, CONVECTOR, rival=None)
        self.assertEqual((done.model, done.taken), (CONVECTOR, False))
        self.assertTrue(done.usable)

    def test_a_worse_known_model_is_replaced(self):
        done = lesson(self.moments, dataclasses.replace(CONVECTOR, heat=1.5, loss=0.3), rival=None)
        self.assertTrue(done.taken)
        self.assertLess(done.error, 0.3)

    def test_a_better_rival_makes_it_unusable(self):
        self.assertFalse(lesson(self.moments, None, rival=0.001).usable)

    def test_a_large_error_is_unusable_even_without_a_rival(self):
        restless = [dataclasses.replace(moment, room=20.0 + 3.0 * ((index // 40) % 2)) for index, moment in
                    enumerate(self.moments)]
        self.assertFalse(lesson(restless, None, rival=None).usable)

    def test_without_enough_history_the_known_model_stays_and_the_reason_is_told(self):
        done = lesson(self.moments[:DAY_STEPS], CONVECTOR, rival=None)
        self.assertEqual((done.model, done.taken, done.usable), (CONVECTOR, False, False))
        self.assertTrue(done.reason)
        self.assertIsNone(lesson([], None, rival=None).model)


class ExamTest(unittest.TestCase):
    """The marks of the exam, with the errors given."""

    def examined(self, new, known=None, rival=None):
        errors = [Miss(error, 0.0, 9) for error in (new, known) if error is not None]
        with (mock.patch.object(LESSON, "learn", return_value=RADIATOR),
              mock.patch.object(LESSON, "misses", side_effect=errors)):
            return lesson([CALM] * 3 * DAY_STEPS, None if known is None else CONVECTOR, rival)

    def test_half_a_degree_is_the_most_a_usable_model_may_miss_by(self):
        self.assertTrue(self.examined(0.5).usable)
        self.assertFalse(self.examined(0.51).usable)

    def test_only_a_better_model_is_taken(self):
        self.assertTrue(self.examined(0.29, known=0.3).taken)
        self.assertFalse(self.examined(0.3, known=0.3).taken)
        self.assertFalse(self.examined(0.31, known=0.3).taken)

    def test_the_rival_may_be_as_good_but_no_better(self):
        self.assertTrue(self.examined(0.2, rival=0.2).usable)
        self.assertFalse(self.examined(0.2, rival=0.19).usable)

    def test_the_least_a_history_must_hold(self):
        def refused(steps, heated):
            """The reason `learn` gives for a calm room of so many steps whose unit heated in so many of them."""
            moments = [dataclasses.replace(CALM, heating=float(index < heated)) for index in range(steps)]
            try:
                learn(moments)
            except NotEnoughHistory as missing:
                return str(missing)
            return ""
        days = 3 * DAY_STEPS
        self.assertIn("3 days needed", refused(days - 1, SIX_HOURS))
        self.assertIn("6 needed", refused(days, SIX_HOURS - 6))
        self.assertIn("6 needed", refused(days, days - SIX_HOURS + 6))
        self.assertEqual(refused(days, SIX_HOURS), "")


class HistoryTest(unittest.TestCase):
    AT = datetime.datetime(2027, 1, 15, 12, tzinfo=UTC)
    STEP = datetime.timedelta(minutes=5)

    def recorded(self, *minutes, **values):
        history = History()
        row = {"room": 21.4, "heating": True, "outdoor": -2.5, "cloud": 40.0, "water": None, **values}
        for minute in minutes:
            history = history.with_row(self.AT + datetime.timedelta(minutes=minute), **row)
        return history

    def moments(self, history):
        return history.moments(lambda at, cloud: None if cloud is None else 2.0 * cloud)

    def test_each_step_has_one_moment_and_a_silence_is_a_gap(self):
        moments = self.moments(self.recorded(0, 2, 5, 15))
        self.assertEqual(moments, [Moment(21.4, 1.0, -2.5, 80.0, None)] * 2 + [Moment(None, None, None, None, None)]
                         + [Moment(21.4, 1.0, -2.5, 80.0, None)])

    def test_the_first_round_of_a_step_counts(self):
        history = self.recorded(0).with_row(self.AT + datetime.timedelta(minutes=3), room=30.0, heating=False,
                                            outdoor=0.0, cloud=None, water=None)
        self.assertEqual(self.moments(history)[0].room, 21.4)

    def test_sixteen_days_are_kept(self):
        history = self.recorded(0, 16 * 24 * 60 + 10)
        self.assertEqual(len(self.moments(history)), 1)

    def test_a_clock_set_back_drops_what_is_later(self):
        self.assertEqual(len(self.moments(self.recorded(0, 60, 5))), 2)

    def test_it_is_plain_json_and_comes_back_whole(self):
        history = self.recorded(0, 5, 10, room=None, cloud=None, water=38.5)
        self.assertEqual(History.from_json(json.loads(json.dumps(history.to_json()))), history)
        with self.assertRaises((TypeError, ValueError)):
            History.from_json([[1, 2]])

    def test_two_weeks_of_a_room_stay_small(self):
        history = self.recorded(*range(0, 24 * 60, 5))
        self.assertLess(len(json.dumps(history.to_json())), 288 * 45)


class WeatherOfTheSimulatorTest(unittest.TestCase):
    def test_it_varies(self):
        self.assertGreater(len({round(outdoor) for outdoor, _ in weather(10)}), 5)
