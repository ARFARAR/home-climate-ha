"""Promises of the pure half of the shell: Home Assistant states in, a snapshot out; commands in, service calls out.
The house is that of tests/house.py."""
import dataclasses
import datetime
import json
import math
import unittest
import zoneinfo

from home_climate.climate import (
    Alert, ClearAlert, Floor, FloorMemory, FloorSettings, FloorUnit, Memory, Mode, Rail, RailSettings, Reading,
    RoomMemory, SetFloor, SetRail, SetRoomSetpoint, SetWaterOffset, Unit, Water, WaterMemory, WaterSettings,
    WaterWindow, decide)
from home_climate.episodes import Subject
from home_climate.forecast import Hour, Place, Point
from home_climate.profile import Profile, parse_profile
from home_climate.snapshot import (
    Fetched, Seen, build, ended_since, failed_attributes, forecast_attributes, forecast_hours,
    memory_from_json, memory_to_json, next_day_start, plans, room_shown, round_attributes, sample, service_calls,
    trace_from_json, trace_point, trace_to_json, traced, weather_ahead, with_preheat)
from tests.house import AIR_AGE, ASKED, HIGH, HOUSE, LIMITS, LOW, PROFILE, SUN, WEATHER, seen, states, with_value

NOW = datetime.datetime(2027, 1, 15, 12, 0)
time = datetime.time


def built(profile=PROFILE, now=NOW, **changes):
    return build(profile, states(**changes), now)


class HouseTest(unittest.TestCase):
    def test_the_states_of_the_tests_are_what_a_round_reads(self):
        self.assertLessEqual(set(PROFILE.entities), set(states()))
        self.assertEqual(set(ASKED.entities), set(states()))

    def test_the_weather_and_the_devices_start_no_round_but_the_rail(self):
        self.assertFalse({WEATHER, SUN, "sensor.balcony", "sensor.tank", "number.water_offset", "climate.heat_pump",
                          "climate.bathroom_floor", "sensor.bathroom_floor", "sensor.rail_humidity",
                          "sensor.living_room_humidity", "climate.study", "sensor.study_panel"} & set(ASKED.watched))
        self.assertLessEqual({"sensor.rail_temperature", "switch.towel_rail"}, set(ASKED.watched))


class BuildTest(unittest.TestCase):
    def test_a_full_set_of_states_gives_the_snapshot(self):
        snapshot = built()
        self.assertEqual((snapshot.now, snapshot.mode), (NOW, Mode.HEATING))
        settings = snapshot.settings
        self.assertEqual((settings.night_start, settings.day_start, settings.preheat_start, settings.precool_start),
                         (time(23, 0), time(7, 0), time(5, 30), time(4, 0)))
        self.assertEqual((settings.preheat_boost, settings.precool_boost), (3, -2))
        self.assertEqual(list(snapshot.rooms), ["bedroom", "living_room", "nursery", "study"])
        hall = snapshot.rooms["living_room"]
        self.assertEqual((hall.heat_day, hall.heat_night, hall.cool, hall.preheat), (23, 18, 20, True))
        self.assertEqual(hall.air, Reading(23.71, AIR_AGE))
        self.assertAlmostEqual(hall.panel, 22.91, places=2)
        self.assertEqual(hall.unit, Unit(setpoint=16, low=LOW, high=HIGH))
        self.assertIsNone(snapshot.rooms["study"].air)
        self.assertFalse(snapshot.rooms["study"].preheat)

    def test_a_setting_is_the_same_as_a_literal_and_in_an_entity(self):
        self.assertEqual(built(ASKED), built(PROFILE))

    def test_a_literal_needs_no_entity(self):
        """Nothing in the house answers: what is known are the literals."""
        only = parse_profile({"mode": "heating", "schedule": {"night_start": "22:30", "day_start": "06:15"},
                              "rooms": {"study": {"unit": "climate.study", "heat_day": 21}}})
        snapshot = build(only, {}, NOW)
        self.assertEqual((snapshot.mode, snapshot.settings.night_start, snapshot.settings.day_start),
                         (Mode.HEATING, time(22, 30), time(6, 15)))
        self.assertEqual((snapshot.rooms["study"].heat_day, snapshot.rooms["study"].heat_night), (21, 21))
        self.assertEqual((snapshot.rooms["study"].cool, snapshot.rooms["study"].unit), (None, None))

    def test_a_setting_may_be_an_attribute(self):
        profile = parse_profile(with_value(with_value(
            HOUSE, "rooms.study.heat_day", "sensor.plan#day"), "schedule.night_start", "sensor.plan#night"))
        plan = seen("ready", day=21, night="22:00")
        snapshot = built(profile, **{"sensor.plan": plan})
        self.assertEqual((snapshot.rooms["study"].heat_day, snapshot.settings.night_start), (21, time(22, 0)))
        # its device does not answer; there is no such attribute
        for gone in (dataclasses.replace(plan, state="unavailable"), seen("ready", day=21)):
            self.assertIn("sensor.plan#night", built(profile, **{"sensor.plan": gone}).settings.missing)

    def test_the_panel_of_a_room_is_the_temperature_of_its_unit_unless_it_has_a_sensor(self):
        self.assertEqual(built().rooms["bedroom"].panel, 22.3)
        gone = seen("unavailable", current_temperature=22.3, min_temp=LOW, max_temp=HIGH)
        self.assertIsNone(built(**{"climate.bedroom": gone}).rooms["bedroom"].panel)

    def test_the_mode_is_read_from_a_select_or_a_climate_entity(self):
        for state, mode in (("heating", Mode.HEATING), ("heat", Mode.HEATING), ("cooling", Mode.COOLING),
                            ("cool", Mode.COOLING)):
            with self.subTest(state=state):
                self.assertIs(built(**{"select.season": seen(state)}).mode, mode)

    def test_a_mode_that_is_neither_is_unknown(self):
        for state in ("unavailable", "unknown", "something"):
            with self.subTest(state=state):
                self.assertIsNone(built(**{"select.season": seen(state)}).mode)
        self.assertIsNone(built(**{"select.season": None}).mode)

    def test_a_value_without_a_number_is_missing_not_zero(self):
        for value in (seen("unavailable"), seen("unknown"), seen(""), seen("nan"), None):
            with self.subTest(value=value):
                hall = built(**dict.fromkeys(("input_number.living_night", "sensor.living_room_air",
                                              "sensor.living_room_panel"), value)).rooms["living_room"]
                self.assertEqual((hall.heat_night, hall.air, hall.panel), (None, None, None))

    def test_a_setpoint_or_a_boost_with_a_fraction_is_missing_and_not_cut_off(self):
        self.assertIsNone(built(**{"input_number.living_day": seen("22.5")}).rooms["living_room"].heat_day)
        self.assertIn("input_number.precool_boost",
                      built(**{"input_number.precool_boost": seen("-1.5")}).settings.missing)

    def test_an_unreachable_unit_is_no_unit(self):
        for value in (seen("unavailable", min_temp=LOW, max_temp=HIGH), seen("unknown", min_temp=LOW, max_temp=HIGH),
                      None):
            with self.subTest(value=value):
                self.assertIsNone(built(**{"climate.study": value}).rooms["study"].unit)

    def test_a_unit_that_is_off_is_still_a_unit(self):
        off = seen("off", temperature=18, min_temp=LOW, max_temp=HIGH)
        self.assertEqual(built(**{"climate.study": off}).rooms["study"].unit, Unit(setpoint=18, low=LOW, high=HIGH))

    def test_a_unit_without_a_setpoint_reports_none(self):
        bare = seen("heat", temperature=None, min_temp=LOW, max_temp=HIGH)
        self.assertEqual(built(**{"climate.study": bare}).rooms["study"].unit, Unit(setpoint=None, low=LOW, high=HIGH))

    def test_a_unit_without_its_range_is_no_unit(self):
        self.assertIsNone(built(**{"climate.study": seen("heat", temperature=18)}).rooms["study"].unit)

    def test_a_missing_time_or_boost_of_the_schedule_stops_the_rooms_and_nothing_else(self):
        self.assertIsNone(built(ASKED).settings.missing)
        for entity in ("input_datetime.night_start", "input_datetime.day_start", "input_datetime.preheat_start",
                       "input_datetime.precool_start", "input_number.preheat_boost", "input_number.precool_boost"):
            for value in (None, seen("unavailable"), seen("unknown")):
                with self.subTest(entity=entity, value=value):
                    snapshot = built(ASKED, **{entity: value})
                    self.assertIn(entity, snapshot.settings.missing)
                    self.assertNotIn(None, (snapshot.settings.floors, snapshot.settings.water, snapshot.settings.rail))
                    decision = decide(snapshot, Memory())
                    self.assertEqual({room.skipped for room in decision.report.values()}, {"schedule missing"})
                    self.assertEqual({command.rule for command in decision.commands} & {"rooms"}, set())
                    self.assertEqual(plans(ASKED, snapshot, hours_from(AT), AT, BERLIN), {})
                    self.assertEqual(round_attributes(snapshot, decision, [False] * len(decision.commands))["reason"],
                                     snapshot.settings.missing)

    def test_without_rooms_the_schedule_cannot_make_a_round_incomplete(self):
        for schedule in ({}, {"schedule": HOUSE["schedule"]}):
            with self.subTest(schedule=schedule):
                snapshot = build(parse_profile({"rail": HOUSE["rail"], **schedule}), {}, NOW)
                self.assertEqual((dict(snapshot.rooms), snapshot.mode), ({}, None))
                self.assertEqual(decide(snapshot, Memory()).commands, ())

    def test_what_the_profile_does_not_describe_is_not_in_the_snapshot(self):
        profile = parse_profile({key: HOUSE[key] for key in ("mode", "schedule", "rooms", "weather")})
        snapshot = built(profile)
        self.assertEqual((dict(snapshot.floors), snapshot.water, snapshot.rail), ({}, None, None))
        settings = snapshot.settings
        self.assertEqual((settings.floors, settings.water, settings.rail), (None, None, None))
        decision = decide(snapshot, Memory())
        shown = round_attributes(snapshot, decision, [False] * len(decision.commands))
        self.assertEqual((shown["floors"], shown["water"], shown["rail"]), ({}, None, None))
        self.assertEqual(set(sample(profile, states(), snapshot, decision).subjects), set(profile.rooms))


RULE_SETTINGS = {  # each group of the settings and the entities it needs
    "floors": ("input_datetime.cheap_start", "input_datetime.cheap_end", "input_number.floor_margin"),
    "water": ("input_datetime.night_heating", "input_datetime.night_heating_end", "input_number.night_offset",
              "input_datetime.night_cooling", "input_datetime.night_cooling_end", "input_number.night_offset_cooling"),
    "rail": ("input_number.rail_low", "input_number.rail_high", "input_number.rail_margin",
             "input_number.rail_margin_warm", "input_number.rail_fallback")}


class LimitTest(unittest.TestCase):
    """The limits of a literal hold for an entity too; what is beyond them is missing, as a value that is no number."""

    def held(self, entity, value):
        """What the snapshot has of a setting whose entity shows this value; None when it is missing."""
        snapshot = built(ASKED, **{entity: seen(value)})
        settings, study = snapshot.settings, snapshot.rooms["study"]
        if settings.missing is not None:
            self.assertIn(entity, settings.missing)
            return None
        for name, group in RULE_SETTINGS.items():
            if entity in group and getattr(settings, name) is None:
                return None
        return {
            "input_number.study_day": lambda: study.heat_day, "input_number.study_night": lambda: study.heat_night,
            "input_number.study_cool": lambda: study.cool,
            "input_number.preheat_boost": lambda: settings.preheat_boost,
            "input_number.precool_boost": lambda: settings.precool_boost,
            "input_number.hall_floor": lambda: snapshot.floors["hall_floor"].target,
            "input_number.floor_margin": lambda: settings.floors.margin_minutes,
            "input_number.night_offset": lambda: settings.water.heating.value,
            "input_number.night_offset_cooling": lambda: settings.water.cooling.value,
            "input_number.rail_low": lambda: settings.rail.low, "input_number.rail_high": lambda: settings.rail.high,
            "input_number.rail_margin": lambda: settings.rail.margin,
            "input_number.rail_margin_warm": lambda: settings.rail.margin_warm,
            "input_number.rail_fallback": lambda: settings.rail.fallback}[entity]()

    def test_an_entity_is_taken_at_both_ends_of_its_limits_and_missing_beyond(self):
        for _path, entity, lowest, highest in LIMITS:
            for value, beyond in ((lowest, lowest - 1), (highest, highest + 1)):
                with self.subTest(entity=entity, value=value):
                    self.assertEqual(self.held(entity, value), value)
                    self.assertIsNone(self.held(entity, beyond))

    def test_a_value_beyond_its_limits_commands_nothing(self):
        hot = {"input_number.bathroom_floor": seen("40.0"), "input_number.living_day": seen("60.0")}
        snapshot = built(now=datetime.datetime(2027, 1, 15, 6, 30), **hot)  # both floors are due
        floors = decide(snapshot, Memory())
        self.assertEqual(floors.floors["bathroom_floor"].skipped, "target missing")
        heated = {command.floor for command in floors.commands if isinstance(command, SetFloor)}
        self.assertEqual(heated, {"hall_floor"})
        rooms = decide(built(**hot), Memory())
        self.assertEqual(rooms.report["living_room"].skipped, "setpoint missing")
        self.assertNotIn("living_room", {getattr(command, "room", None) for command in rooms.commands})

    def test_a_floor_target_with_a_fraction_is_not_missing(self):
        self.assertEqual(self.held("input_number.hall_floor", 28.5), 28.5)

    def test_a_measured_value_has_no_limits(self):
        self.assertEqual(built(**{"sensor.living_room_air": seen("41.0")}).rooms["living_room"].air.value, 41.0)


class BuildDevicesTest(unittest.TestCase):
    def test_a_full_set_of_states_gives_the_devices_and_their_settings(self):
        snapshot = built()
        self.assertEqual(snapshot.settings.floors, FloorSettings(time(0, 0), time(7, 0), 20.0))
        self.assertEqual(snapshot.settings.water, WaterSettings(
            heating=WaterWindow(time(2, 0), time(7, 0), 4.0), cooling=WaterWindow(time(0, 0), time(6, 0), -2.0)))
        self.assertEqual(snapshot.settings.rail, RailSettings(30.0, 40.0, 12.0, 18.0, 65.0))
        off = FloorUnit(on=False, setpoint=30.0, high=35.0)
        self.assertEqual(dict(snapshot.floors), {
            "bathroom_floor": Floor(target=31.0, value=25.4, unit=off),
            "hall_floor": Floor(target=29.0, value=27.5, unit=off)})  # no probe: the thermostat's own temperature
        self.assertEqual(snapshot.water, Water(Mode.HEATING, 4.0, -10.0, 10.0))
        self.assertEqual(snapshot.rail, Rail(
            Reading(25.5, 10.0), Reading(75.0, 20.0), hall_temperature=23.71, hall_humidity=41.0, on=False,
            changed_ago=86400.0))

    def test_a_missing_setting_takes_away_its_own_group_only(self):
        for group, entities in RULE_SETTINGS.items():
            for entity in entities:
                for value in (None, seen("unavailable")):
                    with self.subTest(entity=entity, value=value):
                        settings = built(ASKED, **{entity: value}).settings
                        self.assertEqual({name for name in RULE_SETTINGS if getattr(settings, name) is None}, {group})

    def test_a_floor_whose_probe_is_lost_shows_the_temperature_of_the_thermostat(self):
        lost = {"sensor.bathroom_floor": seen("unavailable")}
        self.assertEqual(built(**lost).floors["bathroom_floor"].value, 27.5)
        neither = built(**lost, **{"climate.bathroom_floor": seen("off", max_temp=35)})
        self.assertIsNone(neither.floors["bathroom_floor"].value)

    def test_a_floor_is_on_when_its_thermostat_heats(self):
        heats = seen("heat", temperature=33, max_temp=35)
        self.assertTrue(built(**{"climate.hall_floor": heats}).floors["hall_floor"].unit.on)

    def test_a_thermostat_that_does_not_answer_or_has_no_range_is_no_unit(self):
        for value in (seen("unavailable", max_temp=35), seen("unknown", max_temp=35), seen("off"), None):
            with self.subTest(value=value):
                floors = built(**{"climate.hall_floor": value}).floors
                self.assertIsNone(floors["hall_floor"].unit)
                self.assertIsNotNone(floors["bathroom_floor"].unit)

    def test_a_missing_target_of_a_floor_is_none(self):
        floors = built(**{"input_number.bathroom_floor": None}).floors
        self.assertEqual((floors["bathroom_floor"].target, floors["hall_floor"].target), (None, 29.0))

    def test_the_mode_of_the_pump_is_its_own_where_the_profile_names_it(self):
        for state, mode in (("cool", Mode.COOLING), ("off", None), ("unavailable", None)):
            with self.subTest(state=state):
                self.assertIs(built(**{"climate.heat_pump": seen(state)}).water.mode, mode)
        self.assertIsNone(built(**{"climate.heat_pump": None}).water.mode)
        own = {key: value for key, value in HOUSE["water"].items() if key != "mode"}
        shared = built(parse_profile({**HOUSE, "water": own}), **{"select.season": seen("cooling")})
        self.assertIs(shared.water.mode, Mode.COOLING)

    def test_an_offset_that_is_missing_or_has_no_range_is_none(self):
        for value in (seen("unavailable", min=-10, max=10), seen("unknown", min=-10, max=10), seen("3.0", min=-10),
                      seen("3.0", max=10), None):
            with self.subTest(value=value):
                self.assertIsNone(built(**{"number.water_offset": value}).water.offset)

    def test_a_plug_that_does_not_answer_is_neither_on_nor_off(self):
        for value in (Seen("unavailable", {}, 0.0, 9.0), Seen("unknown", {}, 0.0, 9.0), None):
            with self.subTest(value=value):
                rail = built(**{"switch.towel_rail": value}).rail
                self.assertEqual((rail.on, rail.changed_ago), (None, None))
        self.assertTrue(built(**{"switch.towel_rail": Seen("on", {}, 0.0, 9.0)}).rail.on)

    def test_a_missing_reading_of_the_rail_is_none(self):
        lost = dict.fromkeys(("sensor.rail_temperature", "sensor.rail_humidity", "sensor.living_room_air",
                              "sensor.living_room_humidity"), seen("unavailable"))
        rail = built(**lost).rail
        self.assertEqual((rail.temperature, rail.humidity, rail.hall_temperature, rail.hall_humidity), (None,) * 4)

    def test_a_rail_without_a_hall_has_nothing_to_compare_with(self):
        alone = {key: value for key, value in HOUSE["rail"].items() if not key.startswith("hall_")}
        rail = built(parse_profile({"rail": alone})).rail
        self.assertEqual((rail.hall_temperature, rail.hall_humidity), (None, None))


class ServiceCallsTest(unittest.TestCase):
    def calls(self, *commands, profile=PROFILE):
        return service_calls(profile, commands)

    def test_a_room_setpoint_is_a_set_temperature_of_its_unit(self):
        self.assertEqual(self.calls(SetRoomSetpoint("rooms", "study", 18)),
                         [("climate", "set_temperature", {"entity_id": "climate.study", "temperature": 18})])

    def test_an_unknown_command_is_an_error(self):
        with self.assertRaises(TypeError):
            self.calls("not a command")

    def test_a_floor_is_switched_on_and_then_gets_its_setpoint(self):
        self.assertEqual(self.calls(SetFloor("floors", "hall_floor", True, 29)), [
            ("climate", "turn_on", {"entity_id": "climate.hall_floor"}),
            ("climate", "set_temperature", {"entity_id": "climate.hall_floor", "temperature": 29})])

    def test_a_floor_is_switched_off(self):
        self.assertEqual(self.calls(SetFloor("floors", "bathroom_floor", False)),
                         [("climate", "turn_off", {"entity_id": "climate.bathroom_floor"})])

    def test_the_water_offset_is_the_value_of_its_number(self):
        self.assertEqual(self.calls(SetWaterOffset("water", -2.0)),
                         [("number", "set_value", {"entity_id": "number.water_offset", "value": -2.0})])

    def test_the_rail_is_switched_by_its_plug(self):
        self.assertEqual(self.calls(SetRail("rail", True), SetRail("rail", False)), [
            ("switch", "turn_on", {"entity_id": "switch.towel_rail"}),
            ("switch", "turn_off", {"entity_id": "switch.towel_rail"})])

    ALERT = Alert("water", "key", "title", "text")
    SHOWN = ("persistent_notification", "create", {"notification_id": "key", "title": "title", "message": "text"})

    def test_an_alert_is_shown_until_cleared_and_pushed_once(self):
        self.assertEqual(self.calls(self.ALERT, ClearAlert("water", "key")), [
            self.SHOWN, ("notify", "phone", {"title": "title", "message": "text"}),
            ("persistent_notification", "dismiss", {"notification_id": "key"})])

    def test_an_alert_is_only_shown_where_the_profile_names_no_action(self):
        self.assertEqual(self.calls(self.ALERT, profile=dataclasses.replace(PROFILE, notify=None)), [self.SHOWN])


def sampled(**changes):
    snapshot = built(**changes)
    return sample(PROFILE, states(**changes), snapshot, decide(snapshot, Memory()))


class SampleTest(unittest.TestCase):
    def test_a_full_set_gives_every_subject_condition_and_action(self):
        result = sampled()
        self.assertEqual(result.now, NOW)
        self.assertEqual(set(result.subjects), {*PROFILE.rooms, "bathroom_floor", "hall_floor"})
        self.assertEqual(result.subjects["living_room"], Subject(value=23.71, target=23, on=True, heating=True))
        self.assertEqual(result.subjects["study"],  # no air sensor: the panel
                         Subject(value=22.9099998474121, target=23, on=True, heating=True))
        self.assertEqual(result.actions["study"], {
            "setpoint": 16, "wanted": 23, "panel": 22.9099998474121, "call": False, "by_air": False})
        self.assertTrue(result.actions["living_room"]["by_air"])
        self.assertEqual(result.actions["hall_floor"], {"setpoint": 30})
        self.assertEqual(result.conditions, {
            "outdoor": 9.0, "cloud": 80.0, "sun_elevation": 20.5, "sun_azimuth": 180.0, "wind": 12.5, "tank": 48.0,
            "humidity": 41.0})

    def test_a_missing_condition_is_none(self):
        result = sampled(**{WEATHER: seen("unavailable", cloud_coverage=80, wind_speed=12.5), SUN: None,
                            "sensor.living_room_humidity": seen("unknown")})
        self.assertEqual({name for name, value in result.conditions.items() if value is None},
                         {"wind", "cloud", "sun_elevation", "sun_azimuth", "humidity"})

    def test_a_floor_that_does_not_answer_is_no_subject(self):
        for value in (seen("unavailable", temperature=31), seen("unknown"), None):
            with self.subTest(value=value):
                result = sampled(**{"climate.hall_floor": value})
                self.assertNotIn("hall_floor", result.subjects)
                self.assertIn("bathroom_floor", result.subjects)

    def test_a_floor_is_a_subject_that_is_on_while_it_heats(self):
        for state, on in (("heat", True), ("off", False)):
            with self.subTest(state=state):
                floor = seen(state, temperature=31, current_temperature=27.5)
                self.assertEqual(sampled(**{"climate.hall_floor": floor}).subjects["hall_floor"],
                                 Subject(value=27.5, target=31, on=on, heating=True))

    def test_a_room_that_is_off_is_a_subject_that_is_off(self):
        off = seen("off", temperature=18, min_temp=LOW, max_temp=HIGH)
        self.assertFalse(sampled(**{"climate.study": off}).subjects["study"].on)

    def test_a_room_that_cools_is_on_and_not_heating(self):
        cools = seen("cool", temperature=18, min_temp=LOW, max_temp=HIGH)
        study = sampled(**{"select.season": seen("cooling"), "climate.study": cools}).subjects["study"]
        self.assertEqual((study.on, study.heating, study.target), (True, False, 20))

    def test_a_room_without_its_unit_or_the_mode_is_no_subject(self):
        self.assertNotIn("study", sampled(**{"climate.study": seen("unavailable")}).subjects)
        self.assertEqual(set(sampled(**{"select.season": seen("unknown")}).subjects), {"bathroom_floor", "hall_floor"})


class EndedSinceTest(unittest.TestCase):
    def test_only_episodes_that_ended_at_or_after_the_time_are_kept(self):
        early, late = {"ended": "2027-01-15T11:59:59"}, {"ended": "2027-01-15T12:00:00"}
        self.assertEqual(ended_since([early, late], NOW), [late])
        self.assertEqual(ended_since([early, late], None), [early, late])


class MemoryJsonTest(unittest.TestCase):
    ROOM = RoomMemory(call=True, since=NOW, offset=2, preheat_until=NOW + datetime.timedelta(hours=2))

    def test_the_memory_survives_its_json_form(self):
        run = FloorMemory("heating", started=NOW, start_value=25.0, peak=26.5,
                          peak_at=NOW + datetime.timedelta(minutes=5), rate=3.2, inside=True)
        memory = Memory(rooms={"study": self.ROOM, "nursery": RoomMemory()},
                        floors={"bathroom_floor": run, "hall_floor": FloorMemory()},
                        water=WaterMemory(last_offset=3.0, alerted=True))
        self.assertEqual(memory_from_json(json.loads(json.dumps(memory_to_json(memory)))), memory)
        self.assertEqual(memory_from_json(memory_to_json(Memory())), Memory())

    def test_a_memory_stored_before_the_floors_and_the_water_is_read(self):
        stored = {"rooms": {"study": {"call": True, "since": NOW.isoformat(), "offset": 2}}}
        self.assertEqual(memory_from_json(stored),
                         Memory(rooms={"study": dataclasses.replace(self.ROOM, preheat_until=None)}))


class RoundAttributesTest(unittest.TestCase):
    def attributes(self, now, **changes):
        snapshot = built(now=now, **changes)
        decision = decide(snapshot, Memory())
        return round_attributes(snapshot, decision, [False] * len(decision.commands))

    def test_the_reports_of_every_rule_are_shown_as_plain_json(self):
        shown = self.attributes(datetime.datetime(2027, 1, 15, 1, 0))
        self.assertEqual(json.loads(json.dumps(shown)), shown)
        self.assertEqual(shown["floors"], {  # at 3 °C/h and twenty minutes before 07:00
            "bathroom_floor": {"target": 31, "state": "idle", "rate": 3.0, "start_at": "2027-01-15T04:48:00",
                               "skipped": None},  # 5.6 °C
            "hall_floor": {"target": 29, "state": "idle", "rate": 3.0, "start_at": "2027-01-15T06:10:00",
                           "skipped": None}})  # 1.5 °C
        self.assertEqual(shown["water"], {"wanted": 0.0, "skipped": None})
        self.assertEqual(shown["rail"], {"wet": True, "wanted": True, "skipped": None})
        self.assertIn({"rule": "water", "value": 0.0, "executed": False}, shown["commands"])

    def test_the_start_shown_is_never_before_the_window(self):
        shown = self.attributes(datetime.datetime(2027, 1, 15, 0, 0), **{"sensor.bathroom_floor": seen("5.0")})
        self.assertEqual(shown["floors"]["bathroom_floor"]["start_at"], "2027-01-15T00:00:00")

    def test_what_is_missing_is_named(self):
        gone = dict.fromkeys(("input_number.living_day", "input_datetime.cheap_end", "input_number.night_offset",
                              "input_number.rail_high"))
        shown = self.attributes(NOW, **gone)
        self.assertEqual(shown["rooms"]["living_room"]["skipped"], "setpoint missing")
        self.assertEqual([shown["floors"]["hall_floor"]["skipped"], shown["water"]["skipped"],
                          shown["rail"]["skipped"]], ["setting missing"] * 3)
        targets = self.attributes(NOW, **{"input_number.bathroom_floor": None})["floors"]
        self.assertEqual(targets["bathroom_floor"]["skipped"], "target missing")

    def test_a_round_that_decided_nothing_has_the_same_attributes(self):
        self.assertEqual(set(failed_attributes("why")), set(self.attributes(NOW)))


class RoomShownTest(unittest.TestCase):
    ROOM = {"target": 23, "call": True, "by_air": True, "setpoint": 24, "skipped": None, "unit": None}

    def shown(self, **changes):
        return room_shown({"rooms": {"living_room": {**self.ROOM, **changes}}}, "living_room")

    def test_the_rooms_shown_are_those_with_an_air_sensor(self):
        self.assertEqual(PROFILE.shown_rooms, ("bedroom", "living_room", "nursery"))

    def test_a_room_shows_its_target_its_call_and_the_correction_of_its_setpoint(self):
        self.assertEqual(self.shown(), {"target": 23, "call": True, "correction": 1})
        self.assertEqual(self.shown(setpoint=22, call=False), {"target": 23, "call": False, "correction": -1})

    def test_it_reads_the_attributes_of_a_real_round(self):
        snapshot = built()
        decision = decide(snapshot, Memory())
        report = decision.report["living_room"]
        self.assertEqual(room_shown(round_attributes(snapshot, decision, [False] * len(decision.commands)),
                                    "living_room"),
                         {"target": report.target, "call": report.call, "correction": report.setpoint - report.target})

    def test_without_a_target_or_a_setpoint_there_is_no_correction(self):
        self.assertEqual(self.shown(setpoint=None, call=False, skipped="why"),
                         {"target": 23, "call": False, "correction": None})
        self.assertEqual(self.shown(target=None, setpoint=None, call=False, skipped="why"),
                         {"target": None, "call": False, "correction": None})

    def test_a_round_that_decided_nothing_shows_nothing(self):
        for attributes in (failed_attributes("why"), {}):
            with self.subTest(attributes=attributes):
                self.assertEqual(room_shown(attributes, "living_room"),
                                 {"target": None, "call": None, "correction": None})


UTC = datetime.timezone.utc
CLOCK = zoneinfo.ZoneInfo("Europe/Berlin")
BERLIN = Place(latitude=52.52, longitude=13.40)
AT = datetime.datetime(2027, 1, 15, 11, 0, tzinfo=UTC)  # NOW in UTC
HOUR = datetime.timedelta(hours=1)


def hours_from(start, count=48, outdoor=5.0, cloud=100.0):
    return [Hour(start + hour * HOUR, outdoor, cloud) for hour in range(count)]


class ForecastHoursTest(unittest.TestCase):
    def hours(self, *entries):
        return forecast_hours(PROFILE, {WEATHER: {"forecast": list(entries)}})

    def test_the_answer_gives_its_hours_in_order(self):
        later = {"datetime": "2027-01-15T12:00:00+00:00", "temperature": 7.4, "cloud_coverage": 100}
        sooner = {"datetime": "2027-01-15T11:00:00+00:00", "temperature": 8, "condition": "sunny"}
        self.assertEqual(self.hours(later, sooner), [Hour(AT, 8.0, None), Hour(AT + HOUR, 7.4, 100.0)])

    def test_a_cloud_cover_no_sky_can_have_is_unknown(self):
        entry = {"datetime": "2027-01-15T11:00:00+00:00", "temperature": 8}
        for cloud, expected in ((-1, None), (101, None), (0, 0.0), (100, 100.0)):
            with self.subTest(cloud=cloud):
                self.assertEqual(self.hours({**entry, "cloud_coverage": cloud}), [Hour(AT, 8.0, expected)])
                shown = TraceTest.point(self, **{WEATHER: seen("cloudy", cloud_coverage=cloud)})
                self.assertEqual(shown.cloud, expected)

    def test_an_entry_without_a_time_its_zone_or_a_temperature_is_left_out(self):
        good = "2027-01-15T12:00:00+00:00"
        self.assertEqual(self.hours(
            {"temperature": 7.4}, {"datetime": None, "temperature": 7.4}, {"datetime": "soon", "temperature": 7.4},
            {"datetime": "2027-01-15T12:00:00", "temperature": 7.4}, {"datetime": good},
            {"datetime": good, "temperature": None}), [])

    def test_an_answer_of_another_shape_is_an_error(self):
        with self.assertRaises(KeyError):
            forecast_hours(PROFILE, {})


class WeatherAheadTest(unittest.TestCase):
    def ahead(self, hours, age=datetime.timedelta(0), now=AT, **changes):
        return weather_ahead(PROFILE, Fetched(now - age, hours), states(**changes), now)

    def test_nothing_fetched_is_no_weather(self):
        self.assertEqual(weather_ahead(PROFILE, None, states(), AT), [])
        self.assertEqual(self.ahead([]), [])

    def test_an_answer_counts_until_it_is_six_hours_old(self):
        hours = hours_from(AT - 6 * HOUR)
        self.assertEqual(self.ahead(hours, age=6 * HOUR), hours)
        self.assertEqual(self.ahead(hours, age=6 * HOUR + datetime.timedelta(seconds=1)), [])

    def test_an_answer_that_begins_with_the_next_hour_is_completed_by_the_present_weather(self):
        hours, now = hours_from(AT + HOUR), AT + datetime.timedelta(minutes=20)
        self.assertEqual(self.ahead(hours, now=now), [Hour(AT, 9.0, 80.0), *hours])
        self.assertEqual(self.ahead(hours, now=now, **{"sensor.balcony": None}), hours)

    def test_a_wider_hole_is_not_filled(self):
        hours = hours_from(AT + 2 * HOUR)
        self.assertEqual(self.ahead(hours), hours)


class TraceTest(unittest.TestCase):
    def point(self, name="living_room", fetched=None, **changes):
        snapshot = built(**changes)
        return trace_point(PROFILE, states(**changes), snapshot, decide(snapshot, Memory()), name, AT, fetched)

    def unit(self, state="heat", **attributes):
        return {"climate.living_room": seen(state, temperature=20, min_temp=LOW, max_temp=HIGH, **attributes)}

    def test_a_round_gives_a_point_of_the_room(self):
        self.assertEqual(self.point(**self.unit(hvac_action="heating")), Point(AT, 23.71, True, 9.0, 80.0))

    def test_heating_is_what_the_unit_reports_it_does(self):
        self.assertIs(self.point(**self.unit(hvac_action="idle")).heating, False)
        for unit in (self.unit(), self.unit("unavailable", hvac_action="heating"), {"climate.living_room": None}):
            with self.subTest(unit=unit):
                self.assertIsNone(self.point(**unit).heating)

    def test_air_that_is_not_trusted_is_a_gap_and_not_the_panel(self):
        for air in (seen("unavailable"), seen("23.71", 7201.0)):
            with self.subTest(air=air):
                self.assertIsNone(self.point(**{"sensor.living_room_air": air}).room)

    def test_missing_weather_is_a_gap(self):
        point = self.point(**{"sensor.balcony": None, WEATHER: seen("cloudy")})
        self.assertEqual((point.outdoor, point.cloud), (None, None))

    def test_missing_weather_is_taken_from_the_forecast_hour_of_the_moment(self):
        gone = {"sensor.balcony": seen("unavailable"), WEATHER: seen("unavailable")}
        hours = [Hour(AT - HOUR, 4.0, 60.0), Hour(AT, 5.0, 100.0), Hour(AT + HOUR, 6.0, 20.0)]
        point = self.point(fetched=Fetched(AT - 3 * HOUR, hours), **gone)
        self.assertEqual((point.outdoor, point.cloud), (5.0, 100.0))

    def test_each_missing_value_is_taken_from_the_forecast_by_itself(self):
        fetched = Fetched(AT, hours_from(AT, outdoor=5.0, cloud=None))
        point = self.point(fetched=fetched, **{"sensor.balcony": None})
        self.assertEqual((point.outdoor, point.cloud), (5.0, 80.0))
        point = self.point(fetched=fetched, **{WEATHER: seen("cloudy")})
        self.assertEqual((point.outdoor, point.cloud), (9.0, None))

    def test_the_present_weather_is_preferred_to_the_forecast(self):
        point = self.point(fetched=Fetched(AT, hours_from(AT)))
        self.assertEqual((point.outdoor, point.cloud), (9.0, 80.0))

    def test_a_forecast_too_old_or_without_the_hour_of_the_moment_leaves_the_gap(self):
        gone = {"sensor.balcony": None, WEATHER: None}
        late, stale = Fetched(AT, hours_from(AT + HOUR)), Fetched(AT - 7 * HOUR, hours_from(AT))
        ended = Fetched(AT, hours_from(AT - 2 * HOUR, count=2))
        for fetched in (late, stale, ended):
            with self.subTest(fetched=fetched.at, first=fetched.hours[0].at):
                point = self.point(fetched=fetched, **gone)
                self.assertEqual((point.outdoor, point.cloud), (None, None))

    def test_the_trace_keeps_two_days(self):
        def at(hours):
            return Point(AT + hours * HOUR, 20.0, False, 5.0, None)

        self.assertEqual(traced([at(-49), at(-48), at(-1)], at(0)), [at(-48), at(-1), at(0)])
        self.assertEqual(traced([], at(0)), [at(0)])

    def test_a_clock_set_back_leaves_the_trace_in_order(self):
        old, late, new = (Point(AT + hours * HOUR, 20.0, False, 5.0, None) for hours in (-1, 2, 0))
        self.assertEqual(traced([old, late], new), [old, new])

    def test_the_trace_survives_its_json_form(self):
        trace = {"living_room": [Point(AT, 23.71, True, 9.0, 80.0), Point(AT + HOUR, None, None, None, None)]}
        self.assertEqual(trace_from_json(json.loads(json.dumps(trace_to_json(trace)))), trace)


class NextDayStartTest(unittest.TestCase):
    def next(self, *now, start=time(7, 0), fold=0):
        return next_day_start(datetime.datetime(*now, tzinfo=CLOCK, fold=fold), start).isoformat()

    def test_before_the_day_starts_it_is_today_and_after_it_tomorrow(self):
        self.assertEqual(self.next(2027, 1, 16, 0, 1), "2027-01-16T07:00:00+01:00")
        self.assertEqual(self.next(2027, 1, 15, 23, 59), "2027-01-16T07:00:00+01:00")
        self.assertEqual(self.next(2027, 1, 16, 6, 59), "2027-01-16T07:00:00+01:00")
        self.assertEqual(self.next(2027, 1, 16, 7, 0), "2027-01-17T07:00:00+01:00")

    def test_the_zone_of_the_next_day_counts(self):
        self.assertEqual(self.next(2027, 10, 30, 23, 0), "2027-10-31T07:00:00+01:00")  # the clock goes back

    def test_the_hour_that_comes_twice_is_not_a_moment_that_has_passed(self):
        self.assertEqual(self.next(2027, 10, 31, 2, 10, start=time(2, 30), fold=1), "2027-11-01T02:30:00+01:00")


class ForecastAttributesTest(unittest.TestCase):
    NOW = datetime.datetime(2027, 1, 15, 23, 0, tzinfo=CLOCK)

    def shown(self, hours=None, trace=None, now=NOW, **changes):
        snapshot = built(now=now.replace(tzinfo=None), **changes)
        weather = hours_from(now.astimezone(UTC)) if hours is None else hours
        made = plans(PROFILE, snapshot, weather, now, BERLIN)
        return forecast_attributes(PROFILE, snapshot, made, trace or {}, now, BERLIN)

    def test_every_room_with_a_model_gets_its_plan_as_plain_json(self):
        shown = self.shown()
        self.assertEqual(json.loads(json.dumps(shown)), shown)
        self.assertEqual(set(shown), {"bedroom", "living_room"})
        hall = shown["living_room"]
        self.assertEqual((hall["target"], hall["ready_at"]), (23, "2027-01-16T07:00:00+01:00"))
        self.assertEqual((hall["needed"], hall["reachable"], hall["skipped"]), (True, True, None))
        self.assertEqual(hall["free"], round(hall["free"], 2))
        self.assertAlmostEqual(hall["free"], 5.0 + 18.71 * math.exp(-0.0125 * 8), delta=0.05)
        start = datetime.datetime.fromisoformat(hall["start"])
        self.assertTrue(self.NOW < start < self.NOW + 8 * HOUR)
        self.assertEqual(start.utcoffset(), HOUR)
        self.assertEqual(hall["errors"], {
            horizon: {"mean_abs": None, "bias": None, "count": 0} for horizon in ("1", "3", "6")})

    def test_each_room_is_computed_by_its_own_model(self):
        bedroom = self.shown()["bedroom"]
        self.assertAlmostEqual(bedroom["free"], 5.0 + 16.4 * math.exp(-0.01 * 8), delta=0.05)

    def test_a_house_without_a_model_has_no_plans(self):
        for profile in (parse_profile({"rail": HOUSE["rail"]}), Profile()):
            with self.subTest(rules=profile.rules):
                snapshot = built(profile)
                self.assertEqual(plans(profile, snapshot, [], self.NOW, BERLIN), {})
                self.assertEqual(forecast_attributes(profile, snapshot, {}, {}, self.NOW, BERLIN), {})

    def test_a_room_that_stays_warm_has_no_start(self):
        hall = self.shown(**{"input_number.living_day": seen("20.0")})["living_room"]
        self.assertEqual((hall["needed"], hall["start"], hall["reachable"]), (False, None, True))

    def test_the_night_setpoint_holds_the_room(self):
        hall = self.shown(hours_from(self.NOW, outdoor=-60.0))["living_room"]
        self.assertEqual(hall["free"], 18.0)

    def test_by_day_the_day_setpoint_holds_the_room_until_the_night_starts(self):
        # 15:00: held at 23.0 until 23:00, then eight free hours; without the day setpoint it would be 20.3
        hall = self.shown(now=self.NOW.replace(hour=15))["living_room"]
        self.assertAlmostEqual(hall["free"], 5.0 + 18.0 * math.exp(-0.0125 * 8), delta=0.05)

    def test_at_night_only_the_night_setpoint_holds_the_room(self):
        for hour in (23, 0):  # 23:00 is the night's first moment
            with self.subTest(hour=hour):
                now = self.NOW.replace(hour=hour)
                self.assertEqual(self.shown(hours_from(now, outdoor=-60.0), now=now)["living_room"]["free"], 18.0)

    def test_the_trace_gives_the_errors(self):
        points = [Point(AT + step * HOUR / 12, 20.0, False, 20.0, 100.0) for step in range(25)]
        shown = self.shown(trace={"living_room": points})
        self.assertGreater(shown["living_room"]["errors"]["1"]["count"], 0)
        self.assertEqual(shown["living_room"]["errors"]["6"]["count"], 0)
        self.assertEqual(shown["bedroom"]["errors"]["1"]["count"], 0)

    def test_a_room_without_a_plan_says_why(self):
        for reason, changes in (
                ("mode is not heating", {"select.season": seen("cooling")}),
                ("mode is not heating", {"select.season": None}), ("no day target", {"input_number.living_day": None}),
                ("no night target", {"input_number.living_night": None}),
                ("no air reading", {"sensor.living_room_air": seen("unavailable")})):
            with self.subTest(reason=reason, changes=changes):
                hall = self.shown(**changes)["living_room"]
                self.assertEqual(hall["skipped"], reason)
                self.assertEqual({hall[key] for key in ("free", "needed", "start", "reachable")}, {None})

    def test_a_forecast_that_is_missing_or_too_short_is_no_forecast(self):
        for hours in ([], hours_from(self.NOW, 3), hours_from(self.NOW, cloud=None)):
            with self.subTest(hours=len(hours)):
                hall = self.shown(hours)["living_room"]
                self.assertTrue(hall["skipped"].startswith("no forecast"))
                self.assertIsNone(hall["free"])


class PreheatFromThePlanTest(unittest.TestCase):
    """The plan's start reaches the core as the room's computed preheat start."""

    NOW = ForecastAttributesTest.NOW

    def planned(self, hours=None, **changes):
        snapshot = built(now=self.NOW.replace(tzinfo=None), **changes)
        weather = hours_from(self.NOW.astimezone(UTC)) if hours is None else hours
        made = plans(PROFILE, snapshot, weather, self.NOW, BERLIN)
        return snapshot, made, with_preheat(snapshot, made)

    def test_a_snapshot_from_the_states_has_no_computed_start(self):
        snapshot, _, _ = self.planned()
        self.assertEqual({room.preheat_start for room in snapshot.rooms.values()}, {None})

    def test_a_plan_that_needs_heating_gives_the_room_its_start_on_the_local_clock(self):
        snapshot, made, changed = self.planned()
        start = datetime.datetime.fromisoformat(made["living_room"]["start"])
        self.assertEqual(changed.rooms["living_room"].preheat_start, start.astimezone(CLOCK).time())
        self.assertEqual(dataclasses.replace(changed.rooms["living_room"], preheat_start=None),
                         snapshot.rooms["living_room"])

    def test_the_rest_of_the_snapshot_is_untouched(self):
        snapshot, _, changed = self.planned()
        self.assertEqual(list(changed.rooms), list(snapshot.rooms))
        self.assertEqual(dataclasses.replace(changed, rooms=snapshot.rooms), snapshot)
        for name in ("nursery", "study"):
            self.assertEqual(changed.rooms[name], snapshot.rooms[name])

    def test_a_plan_that_needs_no_heating_gives_no_start(self):
        _, made, changed = self.planned(**{"input_number.living_day": seen("20.0")})
        self.assertFalse(made["living_room"]["needed"])
        self.assertIsNone(changed.rooms["living_room"].preheat_start)

    def test_no_plan_gives_no_start(self):
        for hours, changes in (([], {}), (None, {"sensor.living_room_air": seen("unavailable")})):
            with self.subTest(hours=hours, changes=changes):
                _, made, changed = self.planned(hours, **changes)
                self.assertIsNotNone(made["living_room"]["skipped"])
                self.assertIsNone(changed.rooms["living_room"].preheat_start)

    def test_an_air_reading_too_old_to_trust_makes_no_plan(self):
        stale = built().settings.tuning.stale + 1.0
        _, made, changed = self.planned(**{"sensor.living_room_air": seen("21.0", stale)})
        self.assertEqual(made["living_room"]["skipped"], "no air reading")
        self.assertIsNone(changed.rooms["living_room"].preheat_start)


if __name__ == "__main__":
    unittest.main()
