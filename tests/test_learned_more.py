"""More of learning in the shell: what a plan is made from, what the user's model is compared on, what a lesson that
changes nothing leaves. The helpers are those of tests/test_learned.py."""
import copy
import dataclasses
import datetime
import json
import unittest
from unittest import mock

from home_climate import learned
from home_climate.forecast import Hour
from home_climate.inertia import History, Lesson
from home_climate.learned import Knowledge, chosen, learned_attributes, learned_plans, lessons_told, noted, taught
from home_climate.profile import parse_profile
from home_climate.snapshot import build
from tests.house import AIR_AGE, HOUSE, PROFILE, seen, states
from tests.inertia_simulator import CONVECTOR, DAY_STEPS
from tests.test_learned import BERLIN, CLOCK, HALL, HOUR, NOW, UTC, house, recorded, weather

WATERED = house(water="sensor.leaving")
KEPT = Lesson(CONVECTOR, taken=False, usable=True, error=0.2, reason=None)


def able(known, **changes):
    """This knowledge with a model that passed its exam."""
    return dataclasses.replace(known, **{"model": CONVECTOR, "usable": True, **changes})


def rows_changed(known, change):
    """The knowledge with `change` laid over every row, its number from the end first: -1 is the newest."""
    count = len(known.history.rows)
    rows = tuple(change(index - count, row) for index, row in enumerate(known.history.rows))
    return dataclasses.replace(known, history=History(rows))


def planned(profile, known, hours=None, now=NOW, **changes):
    """The learned plan of the living room in a round that is noted first, as the shell does it."""
    shown = states(**{"sensor.living_room_air": seen("21.0", AIR_AGE), **changes})
    snapshot = build(profile, shown, now.replace(tzinfo=None))
    known = noted(profile, shown, snapshot, HALL, now, None, known)
    return learned_plans(profile, snapshot, {HALL: known}, weather(at=now) if hours is None else hours, now,
                         BERLIN)[HALL]


class PlanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.known = able(recorded(3))
        cls.watered = able(recorded(3, water=lambda hour: 40.0))

    def test_the_water_of_a_unit_that_rests_says_nothing_of_the_preheat(self):
        """Idle, it cools to the room. Taken for the hours ahead it would call every unit too weak, and start it now."""
        rested = rows_changed(self.watered, lambda at, row: row if row[2] else (*row[:-1], 24.0))
        starts = [datetime.datetime.fromisoformat(planned(WATERED, known, **{"sensor.leaving": seen(water)})["start"])
                  for known, water in ((rested, 24), (self.watered, 40))]
        self.assertLessEqual(abs(starts[0] - starts[1]), datetime.timedelta(minutes=15))

    def test_the_water_ahead_is_that_of_the_last_hours_of_heating(self):
        heated = [at for at, row in enumerate(self.watered.history.rows, -len(self.watered.history.rows)) if row[2]]
        warmer = rows_changed(self.watered, lambda at, row: (*row[:-1], 55.0) if at >= heated[-72] else row)
        self.assertGreater(planned(WATERED, warmer, **{"sensor.leaving": seen(55)})["start"],
                           planned(WATERED, self.watered, **{"sensor.leaving": seen(40)})["start"])

    def test_a_unit_that_never_heated_with_this_water_has_no_plan(self):
        idle = rows_changed(self.watered, lambda at, row: (*row[:2], 0.0, *row[3:]))
        self.assertEqual(planned(WATERED, idle, **{"sensor.leaving": seen(40)})["skipped"], "no water while heating")

    def test_water_missing_for_less_than_an_hour_is_as_it_was(self):
        def gone(steps):
            return rows_changed(self.watered, lambda at, row: row if at < -steps else (*row[:-1], None))

        self.assertEqual(planned(WATERED, gone(11))["start"],
                         planned(WATERED, self.watered, **{"sensor.leaving": seen(40)})["start"])
        self.assertEqual(planned(WATERED, gone(12))["skipped"], "no history")

    def test_a_water_sensor_that_was_never_heard_makes_no_plan(self):
        self.assertEqual(planned(WATERED, self.known)["skipped"], "no history")

    def test_a_water_sensor_silent_for_days_does_not_spoil_the_hours_since(self):
        added = rows_changed(self.watered, lambda at, row: row if at >= -72 else (*row[:-1], None))
        self.assertIsNone(planned(WATERED, added, **{"sensor.leaving": seen(40)})["skipped"])

    def test_a_water_sensor_taken_out_of_the_profile_is_forgotten(self):
        gone = rows_changed(self.watered, lambda at, row: row if at < -24 else (*row[:-1], None))
        never = rows_changed(self.watered, lambda at, row: (*row[:-1], None))
        self.assertEqual(planned(PROFILE, gone), planned(PROFILE, never))

    def test_a_state_of_a_quarter_of_an_hour_ago_is_none_of_now(self):
        late = able(recorded(3, NOW - datetime.timedelta(minutes=15)))
        snapshot = build(PROFILE, states(), NOW.replace(tzinfo=None))
        made = learned_plans(PROFILE, snapshot, {HALL: late}, weather(), NOW, BERLIN)
        self.assertEqual(made[HALL]["skipped"], "no history")

    def test_a_round_follows_two_days_only(self):
        with mock.patch.object(learned.inertia, "follow", wraps=learned.inertia.follow) as follow:
            planned(PROFILE, able(recorded(6)))
        self.assertEqual(len(follow.call_args.args[1]), 2 * DAY_STEPS)

    def test_the_thermostat_holds_the_day_setpoint_until_the_night_starts(self):
        evening = NOW - 2 * HOUR
        with mock.patch.object(learned.inertia, "plan", wraps=learned.inertia.plan) as plan:
            planned(PROFILE, able(recorded(3, until=evening)), now=evening)
        self.assertEqual(plan.call_args.args[6], [23] * 24 + [18] * 8 * 12)
        self.assertEqual(plan.call_args.args[4], 23)

    def test_each_step_has_the_weather_of_its_own_hour(self):
        hours = [dataclasses.replace(hour, outdoor=float(-index)) for index, hour in enumerate(weather())]
        with mock.patch.object(learned.inertia, "plan", wraps=learned.inertia.plan) as plan:
            planned(PROFILE, self.known, hours)
        self.assertEqual([drive.outdoor for drive in plan.call_args.args[5]],
                         [float(-hour) for hour in range(8) for _step in range(12)])

    def test_the_sun_on_the_facades_warms_the_room(self):
        morning = NOW.replace(hour=9)

        def free(cloud, profile):
            hours = [Hour(morning.astimezone(UTC) + hour * HOUR, 5.0, cloud) for hour in range(30)]
            return planned(profile, able(recorded(3, until=morning)), hours, morning)["free"]

        bare = house(facades=None, model=None)
        self.assertGreater(free(0.0, PROFILE), free(100.0, PROFILE))
        self.assertEqual(free(0.0, bare), free(100.0, bare))
        self.assertEqual(free(None, bare), free(100.0, bare))  # without facades nobody asks for the clouds

    def test_unknown_clouds_by_day_are_no_forecast_and_by_night_no_matter(self):
        hours = [dataclasses.replace(hour, cloud=None) for hour in weather()]
        self.assertIsNone(planned(PROFILE, self.known, hours)["skipped"])
        morning = NOW.replace(hour=9)
        hours = [dataclasses.replace(hour, cloud=None) for hour in weather(at=morning)]
        made = planned(PROFILE, able(recorded(3, until=morning)), hours, morning)
        self.assertRegex(made["skipped"], "no forecast: no cloud cover")

    def test_without_a_day_start_there_are_no_plans(self):
        shown = states(**{"input_datetime.day_start": None})
        snapshot = build(PROFILE, shown, NOW.replace(tzinfo=None))
        self.assertEqual(learned_plans(PROFILE, snapshot, {HALL: self.known}, weather(), NOW, BERLIN), {})

    def test_a_room_without_a_model_of_its_own_is_preheated_by_the_learned_one(self):
        control = house(model=None, learning="control")
        made = {HALL: planned(control, self.known)}
        self.assertEqual(chosen(control, {HALL: self.known}, {HALL: {"skipped": "no model"}}, made), made)


class TrustTest(unittest.TestCase):
    """What a lesson found counts for the room it was given on, and for a week."""

    @classmethod
    def setUpClass(cls):
        cls.known = able(recorded(3), learned_at=NOW, tried_at=NOW)

    def after(self, profile, then=PROFILE, now=NOW + datetime.timedelta(minutes=5), known=None):
        """The knowledge after a round with `then` and one with `profile`."""
        for at, described in ((NOW, then), (now, profile)):
            shown = states()
            snapshot = build(described, shown, at.replace(tzinfo=None))
            known = noted(described, shown, snapshot, HALL, at, None, known or self.known)
        return known

    def test_the_same_room_keeps_its_model(self):
        after = self.after(PROFILE)
        self.assertTrue(after.usable)
        self.assertEqual((after.model, len(after.history.rows)), (CONVECTOR, 3 * DAY_STEPS + 2))
        again = learned.knowledge_from_json(json.loads(json.dumps(learned.knowledge_to_json({HALL: after}))))[HALL]
        self.assertEqual(again, after)

    def test_another_sun_or_water_needs_a_new_lesson_at_once(self):
        for profile, then in ((WATERED, PROFILE), (PROFILE, WATERED), (house(facades=None, model=None), PROFILE)):
            after = self.after(profile, then)
            self.assertEqual((after.model, after.usable, after.tried_at), (None, False, None))
            self.assertEqual(len(after.history.rows), 3 * DAY_STEPS + 2)

    def test_the_lesson_after_a_water_sensor_is_added_waits_for_its_water(self):
        """The rows before know no water, and that of this step may have been made before the sensor was named."""
        for name, known, room in (("added", recorded(8), WATERED), ("always silent", recorded(8), WATERED)):
            if name == "added":
                known = self.after(WATERED, PROFILE, now=NOW, known=able(known, learned_at=NOW, tried_at=NOW))
                self.assertTrue(learned.due(known, NOW))
            done = taught(known, room.rooms[HALL], BERLIN, NOW)
            with self.subTest(case=name):
                self.assertEqual((done.model, done.usable, done.tried_at), (None, False, NOW))
                self.assertIn("water", done.reason)

    def test_the_water_of_another_sensor_is_forgotten(self):
        known = able(recorded(3, water=lambda hour: 40.0), learned_at=NOW, tried_at=NOW)
        after = self.after(house(water="sensor.other"), WATERED, known=known)
        self.assertEqual({row[-1] for row in after.history.rows}, {None})

    def test_another_unit_or_air_sensor_begins_anew(self):
        for field, entity in (("unit", "climate.other"), ("air", "sensor.other")):
            data = copy.deepcopy(HOUSE)
            data["rooms"][HALL][field] = entity
            after = self.after(parse_profile(data))
            self.assertEqual((after.model, after.usable, len(after.history.rows)), (None, False, 1))

    def test_other_numbers_of_the_user_change_nothing(self):
        self.assertTrue(self.after(house(model=None, learning="control")).usable)

    def test_a_lesson_counts_for_a_week(self):
        self.assertTrue(self.after(PROFILE, now=NOW + datetime.timedelta(days=7)).usable)
        late = self.after(PROFILE, now=NOW + datetime.timedelta(days=7, minutes=5))
        self.assertEqual((late.usable, late.model), (False, CONVECTOR))
        self.assertIn("days ago", late.reason)

    def test_numbers_no_room_has_are_not_read(self):
        for wrong in (None, "1", 1e9, -1.0):
            stored = learned.knowledge_to_json({HALL: self.known})
            stored[HALL]["model"]["heat"] = wrong
            with self.subTest(wrong=wrong), self.assertRaises((TypeError, ValueError)):
                learned.knowledge_from_json(stored)


class LessonTest(unittest.TestCase):
    def rival(self, known, room=PROFILE.rooms[HALL]):
        """The error of the user's model a lesson is told."""
        with mock.patch.object(learned.inertia, "lesson", return_value=KEPT) as lesson:
            done = taught(known, room, BERLIN, NOW)
        self.assertEqual(lesson.call_args.args[2], done.rival)
        return done.rival

    def test_the_users_model_is_examined_on_the_newest_two_days(self):
        known = recorded(4)
        colder = rows_changed(known, lambda at, row: row if at >= -2 * DAY_STEPS else (*row[:3], row[3] - 9, *row[4:]))
        self.assertEqual(self.rival(known), self.rival(colder))
        newest = rows_changed(known, lambda at, row: (*row[:3], row[3] - 9, *row[4:]))
        self.assertNotEqual(self.rival(known), self.rival(newest))

    def test_the_users_model_is_not_blamed_for_an_open_window(self):
        """As warm outside as inside the room stays as it is, and the model says so; a window is no miss of it."""
        room = house(facades=None, model={"loss": 0.0125, "heat": 1.2}).rooms[HALL]
        still = rows_changed(recorded(3), lambda at, row: (row[0], 20.0, 0.0, 20.0, *row[4:]))
        self.assertAlmostEqual(self.rival(still, room), 0.0)
        aired = rows_changed(still, lambda at, row: (row[0], 18.0, *row[2:]) if -300 <= at < -297 else row)
        self.assertAlmostEqual(self.rival(aired, room), 0.0)

    def test_short_gaps_do_not_spare_the_users_model_its_exam(self):
        known = recorded(4)
        gaps = rows_changed(known, lambda at, row: (*row[:2], None, *row[3:]) if at % 60 == 0 else row)
        self.assertAlmostEqual(self.rival(gaps), self.rival(known), places=1)

    def test_a_users_model_that_cannot_be_examined_keeps_the_learned_one_out(self):
        silent = rows_changed(recorded(4), lambda at, row: (row[0], None, *row[2:]) if at % 60 == 0 else row)
        with mock.patch.object(learned.inertia, "lesson", return_value=KEPT):
            self.assertFalse(taught(silent, PROFILE.rooms[HALL], BERLIN, NOW).usable)
            self.assertTrue(taught(silent, house(model=None).rooms[HALL], BERLIN, NOW).usable)

    def test_a_lesson_that_keeps_the_model_is_a_lesson_too(self):
        before = Knowledge(recorded(1).history, CONVECTOR, False, 0.7, 0.3, NOW - 50 * HOUR, NOW - 25 * HOUR, "why")
        with mock.patch.object(learned.inertia, "lesson", return_value=KEPT):
            after = taught(before, house(model=None).rooms[HALL], BERLIN, NOW)
        self.assertEqual(after, Knowledge(before.history, CONVECTOR, True, 0.2, None, NOW, NOW, None))

    def test_a_lesson_that_broke_leaves_a_model_nobody_examined(self):
        before = able(recorded(1), error=0.2, rival=0.4, learned_at=NOW - 50 * HOUR, tried_at=NOW - 50 * HOUR)
        self.assertEqual(learned.failed(before, "broken", NOW), dataclasses.replace(
            before, usable=False, error=None, rival=None, tried_at=NOW, reason="broken"))


class DueTest(unittest.TestCase):
    def test_the_days_are_counted_by_what_was_recorded(self):
        """A home that was silent for a week has no more to learn from than before."""
        early = recorded(4, until=NOW - datetime.timedelta(days=7)).history.rows
        late = recorded(1).history.rows[DAY_STEPS // 2:]
        self.assertFalse(learned.due(Knowledge(History((*early, *late))), NOW))

    def test_the_night_of_a_clock_change_is_as_long_as_it_is(self):
        """From 23:30 to 22:30 two days later there are 48 hours when the clock is set back in between."""
        given = datetime.datetime(2027, 10, 30, 23, 30, tzinfo=CLOCK)
        known = able(recorded(6), learned_at=given, tried_at=given)
        self.assertTrue(learned.due(known, datetime.datetime(2027, 11, 1, 22, 30, tzinfo=CLOCK)))


class ShownTest(unittest.TestCase):
    def test_an_open_window_is_shown(self):
        def aired(at, row):
            return (row[0], row[1] - 2.0, 0.0, *row[3:]) if at >= -2 else (*row[:2], 0.0, *row[3:])

        known = rows_changed(recorded(1), aired)
        self.assertTrue(learned_attributes(PROFILE, {HALL: known}, {})[HALL]["window_open"])

    def test_the_errors_the_reason_and_the_time_are_shown(self):
        known = able(recorded(1), error=0.123456, rival=0.98765, learned_at=NOW, reason="why")
        shown = learned_attributes(PROFILE, {HALL: known}, {})[HALL]
        self.assertEqual((shown["error"], shown["rival"], shown["reason"]), (0.12, 0.99, "why"))
        self.assertEqual((shown["learned_at"], shown["plan"], shown["used"]), (NOW.isoformat(), None, False))

    def test_a_learned_plan_that_was_not_made_is_not_the_one_used(self):
        control, known = house(learning="control"), able(recorded(1))
        self.assertFalse(learned_attributes(control, {HALL: known}, {})[HALL]["used"])
        self.assertFalse(learned_attributes(control, {HALL: known}, {HALL: {"skipped": "no history"}})[HALL]["used"])

    def test_what_is_told_of_the_lessons(self):
        known = able(recorded(1), error=0.2, tried_at=NOW)
        self.assertEqual(lessons_told({HALL: known}), {HALL: {
            "rows": DAY_STEPS, "usable": True, "error": 0.2, "rival": None, "reason": None, "learned_at": None,
            "tried_at": NOW.isoformat()}})


if __name__ == "__main__":
    unittest.main()
