"""Promises of the model with inertia that `test_inertia.py` leaves open: each test catches a break no other does."""
import ast
import dataclasses
import datetime
import importlib
import json
import math
import random
import unittest
from unittest import mock

from tests import INTEGRATION_DIR
from home_climate.inertia import (
    LIMITS, STEP_HOURS, History, Moment, NotEnoughHistory, State, advance, follow, learn, lesson, misses, open_window,
    plan)
from tests.inertia_simulator import CONVECTOR, DAY_STEPS, FLOOR, RADIATOR, lived, weather

UTC = datetime.UTC
HOUR = round(1 / STEP_HOURS)
SIX_HOURS, WARM_UP = 6 * HOUR, 12 * HOUR
STEP = datetime.timedelta(hours=STEP_HOURS)
NOW = datetime.datetime(2027, 1, 15, 23, tzinfo=UTC)
CALM = Moment(room=20.0, heating=0.0, outdoor=20.0, sun=0.0, water=None)
AIRINGS = [day * DAY_STEPS + hour * HOUR for day in range(10) for hour in (9, 14, 20)]
ALLOWED = {"bisect", "collections.abc", "dataclasses", "datetime", "math", "typing"}  # of the standard library
# By their full names: the package exports functions named like two of these modules.
FIT, LESSON, PLAN = (importlib.import_module(f"home_climate.inertia.{name}") for name in ("fit", "lesson", "plan"))


def without(moments, steps, **fields):
    return [dataclasses.replace(moment, **fields) if index in steps else moment
            for index, moment in enumerate(moments)]


def lived_with_deep_walls(days):
    """A room the model cannot describe: behind the walls is a slower layer, and in the evening there are people."""
    rng, state, deep, on, moments = random.Random(1), State(21.0, 20.5, 0.0, 0.0), 19.0, False, []
    for step, (outdoor, sun) in enumerate(weather(days)):
        hour = step / 12 % 24
        room = round(state.air + rng.gauss(0, 0.03), 1)
        setpoint = 22.0 if 5.5 <= hour < 23 else 19.0
        on = room <= setpoint - 0.2 or (on and room < setpoint)
        moments.append(Moment(room, float(on), outdoor, sun, None))
        state = advance(FLOOR, state, moments[-1])
        state = dataclasses.replace(state, air=state.air + STEP_HOURS * 0.8 * (18 <= hour < 23),
                                    mass=state.mass + STEP_HOURS * 0.25 * (deep - state.mass))
        deep += STEP_HOURS * 0.02 * (state.mass - deep)
    return moments


class PureTest(unittest.TestCase):
    def test_nothing_but_calculation_is_imported(self):
        files = sorted((INTEGRATION_DIR / "inertia").glob("*.py"))
        self.assertTrue(files)
        for path in files:
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                with self.subTest(file=path.name):
                    if isinstance(node, ast.Import):
                        self.assertLessEqual({name.name for name in node.names}, ALLOWED)
                    elif isinstance(node, ast.ImportFrom) and node.level != 1:
                        self.assertIn((node.level, node.module), {(0, name) for name in ALLOWED}
                                      | {(2, "thermal"), (2, "forecast"), (2, "forecast.sun")})
                    elif isinstance(node, ast.Attribute):
                        self.assertNotIn(node.attr, ("now", "utcnow", "today"))


class MissingTest(unittest.TestCase):
    def test_a_step_needs_all_that_acts(self):
        for field in ("heating", "outdoor", "sun"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                advance(CONVECTOR, State(20.0, 20.0, 0.0, 0.0), dataclasses.replace(CALM, **{field: None}))

    def test_a_room_with_a_water_sensor_needs_it(self):
        moments, _ = lived(CONVECTOR, 2, water=lambda hour: 40.0)
        end = len(moments)
        self.assertIsNotNone(follow(CONVECTOR, without(moments, range(end - HOUR, end), water=None)))
        self.assertIsNone(follow(CONVECTOR, without(moments, range(end - HOUR - 1, end), water=None)))

    def test_without_any_air_there_is_no_state(self):
        self.assertIsNone(follow(CONVECTOR, [dataclasses.replace(CALM, room=None)] * 5))

    def test_no_miss_is_counted_before_the_warm_up(self):
        moments, _ = lived(RADIATOR, 3)
        whole = (len(moments) - SIX_HOURS - WARM_UP) // HOUR
        self.assertEqual(misses(RADIATOR, moments, 0).count, whole)
        gap = range(DAY_STEPS, DAY_STEPS + 2 * HOUR)  # one hour of it is held, from the second on nothing is known
        anew = gap.stop + WARM_UP
        after = (len(moments) - SIX_HOURS - anew) // HOUR
        self.assertEqual(misses(RADIATOR, without(moments, gap, outdoor=None), DAY_STEPS).count, after)


class WindowMoreTest(unittest.TestCase):
    FALLEN = dataclasses.replace(CALM, room=19.0)

    def test_a_second_fall_within_the_hour_prolongs_it(self):
        again = dataclasses.replace(CALM, room=19.4)  # a fall, though not as low as the first
        opened = open_window([CALM] * 10 + [self.FALLEN] + [CALM] * 8 + [again] + [CALM] * 30)
        self.assertEqual((opened[9], opened[10], opened[19 + HOUR], opened[20 + HOUR]), (False, True, True, False))

    def test_a_room_that_always_falls_is_no_window_all_day(self):
        restless = [dataclasses.replace(CALM, room=20.0 + step % 7) for step in range(DAY_STEPS)]
        self.assertEqual(sum(open_window(restless)), 3 * HOUR)

    def test_readings_in_tenths_that_are_half_a_degree_apart_are_a_fall(self):
        for tenths in range(150, 280):
            high, low = (dataclasses.replace(CALM, room=value / 10) for value in (tenths, tenths - 5))
            with self.subTest(room=tenths / 10):
                self.assertTrue(open_window([high, low])[1])

    def test_runs_over_an_open_window_are_not_examined(self):
        opened, _ = lived(RADIATOR, 5, opened=[4 * DAY_STEPS + 12 * HOUR])
        # Runs from 07:00 to 12:00 come upon it, those of the hour after it start in it.
        self.assertLess(misses(RADIATOR, opened, 4 * DAY_STEPS).count,
                        misses(RADIATOR, lived(RADIATOR, 5)[0], 4 * DAY_STEPS).count - 5)

    def test_a_window_says_nothing_of_the_walls(self):
        moments, states = lived(RADIATOR, 4, opened=[3 * DAY_STEPS + 12 * HOUR])
        end = 3 * DAY_STEPS + 12 * HOUR + 6
        found = follow(RADIATOR, moments[:end + 1])
        self.assertTrue(open_window(moments)[end])
        self.assertAlmostEqual(found.air, states[end].air, delta=0.15)
        self.assertAlmostEqual(found.mass, states[end].mass, delta=0.05)
        self.assertAlmostEqual(found.unexplained, 0.0, delta=0.1)

    def test_three_airings_a_day_leave_the_numbers_as_good(self):
        for name, truth in (("convector", CONVECTOR), ("radiator", RADIATOR), ("floor", FLOOR)):
            with self.subTest(unit=name):
                learned = learn(lived(truth, 10, opened=AIRINGS)[0])
                self.assertLess(misses(learned, lived(truth, 13, seed=5)[0], 10 * DAY_STEPS).mean_abs, 0.06)


class LearnMoreTest(unittest.TestCase):
    def test_hours_ahead_are_learned_not_the_next_step(self):
        moments = lived_with_deep_walls(13)
        self.assertLess(misses(learn(moments[:10 * DAY_STEPS]), moments, 10 * DAY_STEPS).mean_abs, 0.35)

    def test_half_a_day_of_nonsense_does_not_outweigh_the_others(self):
        moments, _ = lived(RADIATOR, 13)
        odd = [dataclasses.replace(moment, room=moment.room + 6.0) if 0 <= index - 5 * DAY_STEPS < WARM_UP else moment
               for index, moment in enumerate(moments[:10 * DAY_STEPS])]
        self.assertLess(misses(learn(odd), moments, 10 * DAY_STEPS).mean_abs, 0.15)

    def test_a_number_beyond_its_limit_is_held_there(self):
        self.assertEqual(learn(lived(dataclasses.replace(CONVECTOR, heat=30.0), 8)[0]).heat, LIMITS["heat"][1])

    def test_it_descends_from_the_given_model_else_from_three_delays(self):
        moments, _ = lived(CONVECTOR, 5)
        beyond = dataclasses.replace(CONVECTOR, sun=0.0)  # below the limits, where a logarithm has no value
        for start, count in ((None, 3), (CONVECTOR, 1), (beyond, 1)):
            with self.subTest(start=start), mock.patch.object(FIT, "_descend", wraps=FIT._descend) as descend:
                learn(moments, start)
                starts = [call.args[2] for call in descend.call_args_list]
                self.assertEqual(len({model.lag for model in starts}), count)
                self.assertTrue(start is None or starts == [start])

    def test_a_free_run_of_eight_hours_starts_every_sixth_hour(self):
        moments, _ = lived(RADIATOR, 5)
        with mock.patch.object(FIT, "_descend", wraps=FIT._descend) as descend:
            learn(moments, RADIATOR)
        runs = descend.call_args.args[1]
        ready = [first for first in range(WARM_UP, len(moments), SIX_HOURS) if not open_window(moments)[first]]
        self.assertEqual([first for first, _ in runs], ready)
        self.assertEqual(max(hours for _, hours in runs), 8)

    def test_a_history_without_one_free_hour_is_refused(self):
        # A silence of two hours in each twelve: enough moments, but the filter never warms up.
        moments, _ = lived(CONVECTOR, 6)
        silent = without(moments, [step for step in range(len(moments)) if step % WARM_UP < 2 * HOUR], outdoor=None)
        with self.assertRaises(NotEnoughHistory):
            learn(silent)


class PlanMoreTest(unittest.TestCase):
    STATE = State(22.0, 21.5, 0.0, 0.0)
    STEPS = 8 * HOUR

    def ask(self, now=NOW, hours=8, **missing):
        drives = [dataclasses.replace(Moment(None, None, -3.0, 0.0, None), **missing)] * self.STEPS
        return plan(CONVECTOR, self.STATE, now, now + datetime.timedelta(hours=hours), 22.0, drives,
                    [19.0] * self.STEPS)

    def test_what_is_not_known_or_not_ahead_is_refused(self):
        for name, asked in (("outdoor", {"outdoor": None}), ("sun", {"sun": None}), ("past", {"hours": -1}),
                            ("now", {"hours": 0}), ("naive", {"now": NOW.replace(tzinfo=None)})):
            with self.subTest(case=name), self.assertRaises(ValueError):
                self.ask(**asked)

    def test_the_start_is_found_by_halving(self):
        steps, stepper = [], PLAN.stepper

        def counted(model):
            step = stepper(model)
            return lambda *numbers: steps.append(None) or step(*numbers)
        with mock.patch.object(PLAN, "stepper", counted):
            self.ask()
        quarters = self.STEPS // 3
        self.assertLessEqual(len(steps), self.STEPS * (2 + math.ceil(math.log2(quarters))))


class LessonMoreTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.moments, _ = lived(CONVECTOR, 10)

    def test_the_exam_is_on_two_days_not_learned_from_and_then_all_are(self):
        known = dataclasses.replace(CONVECTOR, heat=1.5, loss=0.3)
        with mock.patch.object(LESSON, "learn", side_effect=[RADIATOR, FLOOR]) as learned, \
                mock.patch.object(LESSON, "misses", wraps=misses) as examined:
            done = lesson(self.moments, known, rival=None)
        self.assertEqual(learned.call_args_list,
                         [mock.call(self.moments[:8 * DAY_STEPS], known), mock.call(self.moments, RADIATOR)])
        self.assertEqual(examined.call_args_list, [mock.call(RADIATOR, self.moments, 8 * DAY_STEPS),
                                                   mock.call(known, self.moments, 8 * DAY_STEPS)])
        self.assertEqual((done.model, done.taken), (FLOOR, True))
        self.assertEqual(done.error, misses(RADIATOR, self.moments, 8 * DAY_STEPS).mean_abs)

    def test_a_model_that_misses_by_more_than_half_a_degree_is_taken_but_unusable(self):
        weaker = dataclasses.replace(CONVECTOR, heat=2.5)  # the unit gives half its heat in the newest two days
        done = lesson(self.moments[:8 * DAY_STEPS] + lived(weaker, 10)[0][8 * DAY_STEPS:], None, rival=None)
        self.assertGreater(done.error, 0.5)
        self.assertEqual((done.taken, done.usable, done.reason), (True, False, None))

    def test_without_an_exam_nothing_is_taken(self):
        silent = without(self.moments, range(8 * DAY_STEPS, 10 * DAY_STEPS), room=None)
        done = lesson(silent, CONVECTOR, rival=None)
        self.assertEqual((done.model, done.taken, done.usable, done.error), (CONVECTOR, False, False, None))
        self.assertTrue(done.reason)


class HistoryMoreTest(unittest.TestCase):
    ROW = {"room": 21.4, "heating": True, "outdoor": -2.5, "cloud": 40.0, "water": None}

    def test_all_of_sixteen_days_is_kept(self):
        history = History().with_row(NOW, **self.ROW).with_row(NOW + datetime.timedelta(days=16) - STEP, **self.ROW)
        self.assertEqual(len(history.moments(lambda at, cloud: 0.0)), 16 * DAY_STEPS)

    def test_the_sun_is_asked_for_at_the_middle_of_the_step(self):
        asked = []
        local = NOW.astimezone(datetime.timezone(datetime.timedelta(hours=1))) + datetime.timedelta(minutes=4)
        History().with_row(local, **self.ROW).moments(lambda at, cloud: asked.append((at, cloud)))
        self.assertEqual(asked, [(NOW + STEP / 2, 40.0)])
        self.assertEqual(asked[0][0].utcoffset(), datetime.timedelta(0))

    def test_long_numbers_are_cut(self):
        history = History().with_row(NOW, 21.123456789, False, -2.987654321, 33.333333333, 38.123456789)
        self.assertLess(len(json.dumps(history.to_json()[0])), 50)

    def test_what_is_broken_raises(self):
        [good] = History().with_row(NOW, **self.ROW).to_json()
        for name, stored in (
                ("no list", None), ("short", [good[:-1]]), ("long", [[*good, 1.0]]), ("text", [[*good[:-1], "warm"]]),
                ("no number", [[*good[:-1], math.nan]]), ("endless", [[*good[:-1], math.inf]]),
                ("half a step", [[good[0] + 0.5, *good[1:]]]), ("no step", [[None, *good[1:]]]),
                ("twice", [good, good]), ("disorder", [[good[0] + 1, *good[1:]], good])):
            with self.subTest(stored=name), self.assertRaises((TypeError, ValueError)):
                History.from_json(stored)
        for name, at, room in (("no number", NOW, math.nan), ("naive time", NOW.replace(tzinfo=None), 21.0)):
            with self.subTest(row=name), self.assertRaises(ValueError):
                History().with_row(at, **{**self.ROW, "room": room})
