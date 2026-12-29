"""Promises of the profile that tests/test_profile.py leaves open: both ends of every limit, what may stand where."""
import unittest

from home_climate.climate import RailTuning
from home_climate.profile import Entity, ProfileError, parse_profile
from tests.house import HOUSE, LIMITS, PROFILE, asked, with_value


def without(data, path):
    """A copy of the profile's mapping without the value at `path`."""
    name, _, rest = path.partition(".")
    if rest:
        return {**data, name: without(data[name], rest)}
    return {key: value for key, value in data.items() if key != name}


class RefusalTest(unittest.TestCase):
    """What the other tests share."""

    def refused(self, data, place):
        with self.assertRaisesRegex(ProfileError, place):
            parse_profile(data)

    def refused_at(self, path, value):
        self.refused(with_value(HOUSE, path, value), path.replace(".", r"\."))


class LimitTest(RefusalTest):
    def test_a_literal_is_taken_at_both_ends_of_its_limits_and_refused_beyond(self):
        for path, _entity, lowest, highest in LIMITS:
            for value, beyond in ((lowest, lowest - 1), (highest, highest + 1)):
                with self.subTest(path=path, value=value):
                    parse_profile(with_value(asked(), path, value))
                    self.refused(with_value(asked(), path, beyond), path.replace(".", r"\."))

    def test_the_limit_of_the_rail_is_the_safety_limit_of_the_core(self):
        self.refused_at("rail.high", RailTuning().safety + 0.1)

    def test_a_fraction_is_refused_where_the_core_takes_whole_degrees(self):
        for path, value in (("rooms.study.heat_night", 18.5), ("rooms.study.cool", 24.0),
                            ("schedule.preheat_boost", 0.5), ("schedule.precool_boost", -0.5),
                            ("floors.floors.hall_floor.target", 28.5)):
            with self.subTest(path=path):
                self.refused_at(path, value)

    def test_the_lower_threshold_of_the_rail_is_below_the_upper(self):
        self.refused({"rail": {**HOUSE["rail"], "low": 40, "high": 40}}, "rail: low 40 is not below high 40")

    def test_a_time_is_written_in_full(self):
        for value in ("7:00", "24:00", "07:60", "07", "0700", "07:00+01:00", 7, 25200, None, True):
            with self.subTest(value=value):
                self.refused_at("floors.cheap_start", value)
        floors = parse_profile(with_value(HOUSE, "floors.cheap_start", "00:00:30")).floors
        self.assertEqual(floors.cheap_start.second, 30)


class ShapeTest(RefusalTest):
    def test_a_room_that_is_only_cooled(self):
        data = {"mode": "cooling", "schedule": HOUSE["schedule"], "rooms": {"study": {"unit": "climate.a", "cool": 24}}}
        room = parse_profile(data).rooms["study"]
        self.assertEqual((room.heat_day, room.heat_night, room.cool), (None, None, 24))
        self.refused(with_value(data, "rooms.study", {"unit": "climate.a", "cool": 24, "heat_night": 18}), "heat_day")

    def test_the_night_is_as_warm_as_the_day_unless_it_is_set(self):
        room = parse_profile(without(HOUSE, "rooms.living_room.heat_night")).rooms["living_room"]
        self.assertEqual(room.heat_night, Entity("input_number.living_day"))

    def test_a_forecast_needs_the_setpoint_of_the_day(self):
        room = {"unit": "climate.a", "cool": 24, "air": "sensor.a", "forecast": {"model": {"loss": 0.01, "heat": 1}}}
        self.refused(with_value(HOUSE, "rooms.study", room), r"rooms\.study\.forecast.*heat_day")

    def test_a_section_that_lists_nothing_is_refused(self):
        self.refused({**HOUSE, "rooms": {}}, "rooms: nothing is listed")

    def test_a_profile_that_is_no_mapping_is_refused(self):
        for data in ("rooms", ["rooms"], 5):
            with self.subTest(data=data):
                self.refused(data, "profile")

    def test_names_are_those_entity_ids_can_be_made_of(self):
        room = HOUSE["rooms"]["study"]
        for name in ("Study", "my study", "my-study", "_study", "a__b", "", 5, True, "büro"):
            with self.subTest(name=name):
                self.refused({**HOUSE, "rooms": {name: room}}, "rooms")
                self.refused({**HOUSE, "journal": {name: "sensor.x"}}, "journal")

    def test_a_device_is_an_entity_of_its_domain_and_never_an_attribute(self):
        for path, value in (
                ("rooms.study.unit", "climate.a#b"), ("floors.floors.hall_floor.unit", "switch.a"),
                ("water.offset", "input_number.a"), ("water.offset", "number.a#b"), ("rail.plug", "switch.a#b"),
                ("weather.forecast", "weather.home#temperature"), ("notify", "notify.phone#a"), ("notify", "phone")):
            with self.subTest(path=path, value=value):
                self.refused_at(path, value)

    def test_a_reading_is_an_entity(self):
        for path in ("rooms.study.panel", "floors.floors.bathroom_floor.probe", "rail.temperature", "rail.humidity",
                     "rail.hall_temperature", "rail.hall_humidity", "weather.outdoor", "weather.cloud", "journal.wind"):
            for value in (21, "21", "Sensor.a", "sensor.a#", None):
                with self.subTest(path=path, value=value):
                    self.refused_at(path, value)

    def test_an_attribute_may_have_any_name(self):
        journal = parse_profile({"journal": {"wind": "weather.home#Wind Speed (max)"}}).journal
        self.assertEqual(journal["wind"], Entity("weather.home", "Wind Speed (max)"))

    def test_a_floor_on_the_unit_of_another_floor_is_refused(self):
        self.refused(with_value(HOUSE, "floors.floors.hall_floor.unit", "climate.bathroom_floor"),
                     r"hall_floor\.unit: climate\.bathroom_floor")

    def test_the_facades_of_thirds_are_whole(self):
        path, thirds = "rooms.bedroom.forecast.facades", [{"azimuth": at, "share": 0.33} for at in (0, 90, 360)]
        self.assertEqual(len(parse_profile(with_value(HOUSE, path, thirds)).rooms["bedroom"].facades), 3)
        self.refused_at(path, thirds[:2])

    def test_a_profile_cannot_be_changed(self):
        for mapping in (PROFILE.rooms, PROFILE.floors.floors, PROFILE.journal, PROFILE.switches):
            with self.assertRaises(TypeError):
                mapping["study"] = None


class SwitchesTest(unittest.TestCase):
    def test_a_rule_without_a_switch_of_the_user_gets_one_of_its_own(self):
        self.assertEqual(PROFILE.own_switches, ("rooms", "floors", "water", "rail"))
        users = {"floors": "input_boolean.floors", "rail": "switch.rail_control"}
        self.assertEqual(parse_profile({**HOUSE, "switches": users}).own_switches, ("rooms", "water"))


if __name__ == "__main__":
    unittest.main()
