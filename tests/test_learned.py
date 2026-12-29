"""What the shell keeps and shows of learning: rows of history from the states, when a lesson is due, what it leaves,
the plan of the learned model and which plan is used. The house is that of tests/house.py."""
import copy
import dataclasses
import datetime
import json
import unittest
import zoneinfo

from home_climate.forecast import Hour, Place
from home_climate.inertia import History
from home_climate.learned import (
    Knowledge, chosen, due, knowledge_from_json, knowledge_to_json, learned_attributes, learned_plans, noted, taught,
    with_waits)
from home_climate.profile import parse_profile
from home_climate.snapshot import Fetched, build, plans
from tests.house import AIR_AGE, HOUSE, PROFILE, seen, states
from tests.inertia_simulator import CONVECTOR, DAY_STEPS, lived

UTC = datetime.UTC
CLOCK = zoneinfo.ZoneInfo("Europe/Berlin")
BERLIN = Place(52.52, 13.40)
NOW = datetime.datetime(2027, 1, 15, 23, 0, tzinfo=CLOCK)
STEP, HOUR, DAY = datetime.timedelta(minutes=5), datetime.timedelta(hours=1), datetime.timedelta(days=1)
HALL = "living_room"


def house(**forecast):
    """The house with these fields of the living room's forecast; None takes one out."""
    data = copy.deepcopy(HOUSE)
    section = {**data["rooms"][HALL]["forecast"], **forecast}
    data["rooms"][HALL]["forecast"] = {key: value for key, value in section.items() if value is not None}
    return parse_profile(data)


def weather(outdoor=-3.0, hours=30, at=NOW):
    return [Hour(at.astimezone(UTC) + hour * HOUR, outdoor, 100.0) for hour in range(hours)]


def row(profile=PROFILE, at=NOW, fetched=None, **changes):
    """The one row a round leaves of the living room."""
    shown = states(**changes)
    snapshot = build(profile, shown, at.replace(tzinfo=None))
    return noted(profile, shown, snapshot, HALL, at, fetched, Knowledge()).history.rows[0][1:]


def recorded(days, until=NOW, model=CONVECTOR, water=None):
    """Knowledge of a room that lived `days` until `until`, without a lesson."""
    history, moments = History(), lived(model, days, water=water)[0]
    for index, moment in enumerate(moments):
        history = history.with_row(until - (len(moments) - index) * STEP, moment.room, bool(moment.heating),
                                   moment.outdoor, 100.0, moment.water)
    return Knowledge(history=history)


class NotedTest(unittest.TestCase):
    def test_a_round_leaves_a_row_of_what_it_saw(self):
        unit = seen("heat", temperature=16, current_temperature=22.3, min_temp=16, max_temp=26, hvac_action="heating")
        self.assertEqual(row(**{"climate.living_room": unit}), (23.71, 1.0, 9.0, 80.0, None))
        idle = seen("heat", temperature=16, current_temperature=22.3, min_temp=16, max_temp=26, hvac_action="idle")
        self.assertEqual(row(**{"climate.living_room": idle})[1], 0.0)

    def test_what_is_not_known_is_no_number(self):
        self.assertIsNone(row()[1])  # the unit does not tell whether it heats
        self.assertIsNone(row(**{"sensor.living_room_air": seen("23.7", 99999.0)})[0])
        self.assertIsNone(row(**{"sensor.balcony": None})[2])

    def test_outside_the_heating_season_nothing_is_said_of_heating(self):
        idle = seen("cool", temperature=16, current_temperature=22.3, min_temp=16, max_temp=26, hvac_action="idle")
        self.assertIsNone(row(**{"select.season": seen("cooling"), "climate.living_room": idle})[1])

    def test_missing_weather_is_taken_from_the_forecast_of_the_hour(self):
        fetched = Fetched(NOW, weather(outdoor=-7.0))
        self.assertEqual(row(fetched=fetched, **{"sensor.balcony": None})[2], -7.0)

    def test_the_water_is_that_of_the_rooms_sensor(self):
        self.assertEqual(row(house(water="sensor.leaving"), **{"sensor.leaving": seen("38.5")})[4], 38.5)
        self.assertIsNone(row(house(water="sensor.leaving"))[4])


class DueTest(unittest.TestCase):
    def test_the_first_lesson_waits_for_six_days(self):
        self.assertFalse(due(recorded(5), NOW))
        self.assertTrue(due(recorded(6), NOW))
        self.assertFalse(due(Knowledge(), NOW))

    def test_the_next_one_comes_two_days_after_a_lesson_and_a_day_after_a_failed_one(self):
        known = recorded(6)
        learned = dataclasses.replace(known, model=CONVECTOR, learned_at=NOW - 47 * HOUR, tried_at=NOW - 47 * HOUR)
        self.assertFalse(due(learned, NOW))
        self.assertTrue(due(learned, NOW + 2 * HOUR))
        failed = dataclasses.replace(known, tried_at=NOW - 23 * HOUR, reason="too little")
        self.assertFalse(due(failed, NOW))
        self.assertTrue(due(failed, NOW + 2 * HOUR))

    def test_a_clock_set_back_does_not_stop_the_learning(self):
        self.assertTrue(due(dataclasses.replace(recorded(6), tried_at=NOW + 30 * DAY), NOW))


class TaughtTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.known = recorded(8)
        cls.done = taught(cls.known, house(model=None).rooms[HALL], BERLIN, NOW)

    def test_a_lesson_leaves_a_usable_model_and_its_time(self):
        self.assertTrue(self.done.usable)
        self.assertLess(self.done.error, 0.3)
        self.assertEqual((self.done.learned_at, self.done.tried_at, self.done.reason), (NOW, NOW, None))
        self.assertIsNone(self.done.rival)
        self.assertEqual(self.done.history, self.known.history)

    def test_the_hand_given_model_is_the_rival(self):
        done = taught(self.known, PROFILE.rooms[HALL], BERLIN, NOW)
        self.assertGreater(done.rival, done.error)
        self.assertTrue(done.usable)

    def test_a_failed_lesson_keeps_the_model_and_says_why(self):
        before = dataclasses.replace(recorded(1), model=CONVECTOR, learned_at=NOW - 9 * DAY, usable=True, error=0.2)
        after = taught(before, PROFILE.rooms[HALL], BERLIN, NOW)
        self.assertEqual((after.model, after.learned_at, after.tried_at), (CONVECTOR, NOW - 9 * DAY, NOW))
        self.assertFalse(after.usable)
        self.assertTrue(after.reason)

    def test_knowledge_is_plain_json_and_comes_back_whole(self):
        for knowledge in (self.done, self.known, Knowledge()):
            stored = json.loads(json.dumps(knowledge_to_json({HALL: knowledge})))
            self.assertEqual(knowledge_from_json(stored), {HALL: knowledge})
        with self.assertRaises((KeyError, TypeError, ValueError)):
            knowledge_from_json({HALL: {"history": []}})


class PlansTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.known = dataclasses.replace(recorded(3), model=CONVECTOR, usable=True, error=0.1, learned_at=NOW,
                                        tried_at=NOW)

    def made(self, profile=PROFILE, known=None, hours=None, **changes):
        shown = states(**{"sensor.living_room_air": seen("21.0", AIR_AGE), **changes})
        snapshot = build(profile, shown, NOW.replace(tzinfo=None))
        ahead = weather() if hours is None else hours
        learned = learned_plans(profile, snapshot, {HALL: known or self.known}, ahead, NOW, BERLIN)
        return snapshot, plans(profile, snapshot, ahead, NOW, BERLIN), learned

    def test_the_learned_plan_has_the_form_of_the_other(self):
        _, given, learned = self.made()
        self.assertEqual(json.loads(json.dumps(learned)), learned)
        self.assertEqual(set(learned[HALL]), set(given[HALL]))
        self.assertTrue(learned[HALL]["needed"] and learned[HALL]["reachable"])
        start = datetime.datetime.fromisoformat(learned[HALL]["start"])
        self.assertTrue(NOW < start < NOW + 8 * HOUR)
        self.assertEqual(start.utcoffset(), HOUR)

    def test_a_room_without_a_learned_plan_says_why(self):
        for reason, known, changes in (
                ("nothing learned yet", recorded(1), {}),
                ("mode is not heating", None, {"select.season": seen("cooling")}),
                ("no night target", None, {"input_number.living_night": None}),
                ("no air reading", None, {"sensor.living_room_air": seen("unavailable")}),
                ("no air reading", None, {"sensor.living_room_air": seen("21.0", 99999.0)}),
                ("no history", dataclasses.replace(self.known, history=History()), {}),
                ("no history", dataclasses.replace(self.known, history=recorded(3, NOW - 2 * HOUR).history), {})):
            with self.subTest(reason=reason):
                learned = self.made(known=known, **changes)[2][HALL]
                self.assertEqual((learned["skipped"], learned["start"]), (reason, None))
        self.assertTrue(self.made(hours=weather(hours=3))[2][HALL]["skipped"].startswith("no forecast"))
        self.assertEqual(self.made(hours=[])[2][HALL]["skipped"], "no forecast")

    def test_a_room_without_a_model_of_its_own_says_so(self):
        self.assertEqual(self.made(house(model=None))[1][HALL]["skipped"], "no model")

    def test_a_room_that_does_not_learn_has_no_learned_plan(self):
        self.assertNotIn(HALL, self.made(house(learning="none"))[2])

    def test_only_a_usable_model_that_may_control_is_used(self):
        control, unusable = house(learning="control"), dataclasses.replace(self.known, usable=False)
        for name, profile, known, used in (
                ("shadow", PROFILE, self.known, False), ("control", control, self.known, True),
                ("unusable", control, unusable, False)):
            with self.subTest(case=name):
                _, given, learned = self.made(profile, known)
                plan = chosen(profile, {HALL: known}, given, learned)
                self.assertEqual(plan[HALL], (learned if used else given)[HALL])
                self.assertEqual(plan["bedroom"], given["bedroom"])
                self.assertNotEqual(learned[HALL]["start"], given[HALL]["start"])

    def test_without_a_learned_plan_the_other_is_used(self):
        control = house(learning="control")
        empty = dataclasses.replace(self.known, history=History())
        _, given, learned = self.made(control, empty)
        self.assertEqual(chosen(control, {HALL: empty}, given, learned), given)

    def test_warmer_water_while_it_heats_starts_later(self):
        profile = house(water="sensor.leaving")
        starts = []
        for water in (36.0, 50.0):
            known = dataclasses.replace(recorded(3, water=lambda hour: water), model=CONVECTOR, usable=True)
            starts.append(self.made(profile, known)[2][HALL]["start"])
        self.assertLess(*starts)

    def test_a_used_plan_with_half_an_hour_to_spare_puts_a_begun_preheat_off(self):
        control, snapshot = house(learning="control"), self.made()[0]
        late = {"free": 19.0, "needed": True, "start": None, "reachable": True, "skipped": None}
        none = {**late, "needed": False}
        unknown = {**late, "needed": None, "reachable": None, "skipped": "no forecast"}
        for name, profile, plan, minutes, waits in (
                ("half an hour", control, late, 30, True), ("less", control, late, 29, False),
                ("no need", control, none, None, True), ("no plan", control, unknown, None, False),
                ("only shown", PROFILE, late, 90, False)):
            start = None if minutes is None else (NOW + datetime.timedelta(minutes=minutes)).isoformat()
            with self.subTest(case=name):
                after = with_waits(snapshot, profile, {HALL: self.known}, {HALL: {**plan, "start": start}}, NOW)
                self.assertEqual(after.rooms[HALL].preheat_waits, waits)
                self.assertFalse(after.rooms["bedroom"].preheat_waits)
        unusable = {HALL: dataclasses.replace(self.known, usable=False)}
        self.assertFalse(with_waits(snapshot, control, unusable, {HALL: none}, NOW).rooms[HALL].preheat_waits)

    def test_what_is_shown(self):
        _, _, learned = self.made()
        shown = learned_attributes(PROFILE, {HALL: self.known}, learned)
        self.assertEqual(set(shown), {"bedroom", HALL})
        hall = shown[HALL]
        self.assertEqual(json.loads(json.dumps(hall)), hall)
        self.assertEqual((hall["state"], hall["used"], hall["error"], hall["rival"]), ("learned", False, 0.1, None))
        self.assertEqual(hall["days"], 3.0)
        self.assertEqual(hall["plan"], learned[HALL])
        self.assertFalse(hall["window_open"])
        self.assertEqual(hall["model"]["lag"], CONVECTOR.lag)
        self.assertEqual(shown["bedroom"]["state"], "collecting")
        unusable = dataclasses.replace(self.known, usable=False)
        self.assertEqual(learned_attributes(PROFILE, {HALL: unusable}, learned)[HALL]["state"], "not usable")
        used = learned_attributes(house(learning="control"), {HALL: self.known}, learned)[HALL]
        self.assertTrue(used["used"])


if __name__ == "__main__":
    unittest.main()
