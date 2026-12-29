"""What the profile promises: a mapping as the user writes it in, an immutable `Profile` out. Every value is a
number, a time or an entity that holds it. What is not understood is refused with its place, never skipped."""
import dataclasses
import datetime
import math
import unittest

from home_climate.climate import Mode
from home_climate.forecast import Facade
from home_climate.profile import (
    Entity, FloorProfile, Profile, ProfileError, RoomProfile, WindowProfile, parse_profile)
from home_climate.thermal import Model

SMALLEST = {
    "mode": "heating",
    "schedule": {"night_start": "23:00", "day_start": "07:00"},
    "rooms": {"bedroom": {"unit": "climate.bedroom", "heat_day": 22}},
}
FORECAST = {"facades": [{"azimuth": 135, "share": 0.7}, {"azimuth": 225, "share": 0.3}],
            "model": {"loss": 0.01, "heat": 1.5, "sun": 0.002, "base": 0.1}}
FLOORS = {"cheap_start": "00:00", "cheap_end": "07:00", "margin_minutes": 15,
          "floors": {"bathroom": {"unit": "climate.bathroom_floor", "target": 28}}}
WATER = {"offset": "number.water_offset", "heating": {"start": "00:00", "end": "06:00", "value": 3}}
RAIL = {"plug": "switch.towel_rail", "temperature": "sensor.rail_temperature", "humidity": "sensor.rail_humidity",
        "low": 30, "high": 40, "margin": 10, "margin_warm": 10, "fallback": 65}


def clock(hour, minute=0):
    return datetime.time(hour, minute)


def changed(path, value):
    """SMALLEST with every other section added, and the value at `path` ("rooms.bedroom.unit") set, or deleted
    when it is `...`."""
    def copy(node):
        return {key: copy(inner) for key, inner in node.items()} if isinstance(node, dict) else node

    whole = copy({**SMALLEST, "floors": FLOORS, "water": WATER, "rail": RAIL, "weather": {"forecast": "weather.home"}})
    whole["rooms"]["bedroom"] |= {"air": "sensor.bedroom_air", "forecast": copy(FORECAST)}
    *above, last = path.split(".")
    node = whole
    for key in above:
        node = node[key]
    if value is ...:
        del node[last]
    else:
        node[last] = value
    return whole


class SmallestTest(unittest.TestCase):
    def test_no_profile_configures_nothing(self):
        for nothing in (None, {}):
            self.assertEqual(parse_profile(nothing), Profile())
        self.assertEqual((Profile().rules, Profile().entities, Profile().watched), ((), ("sun.sun",), ()))

    def test_a_room_needs_its_unit_and_one_setpoint(self):
        profile = parse_profile(SMALLEST)
        self.assertEqual(profile.mode, Mode.HEATING)
        self.assertEqual(dict(profile.rooms), {"bedroom": RoomProfile(
            unit="climate.bedroom", heat_day=22, heat_night=22, cool=None, air=None,
            panel=Entity("climate.bedroom", "current_temperature"), preheat=True, facades=(), model=None)})
        self.assertEqual(profile.rules, ("rooms",))

    def test_what_the_schedule_leaves_out_has_no_effect(self):
        schedule = parse_profile(SMALLEST).schedule
        self.assertEqual((schedule.night_start, schedule.day_start), (clock(23), clock(7)))
        self.assertEqual((schedule.preheat_start, schedule.precool_start), (clock(7), clock(7)))  # empty windows
        self.assertEqual((schedule.preheat_boost, schedule.precool_boost), (0, 0))

    def test_an_empty_window_follows_a_day_start_that_is_an_entity(self):
        data = {**SMALLEST, "schedule": {"night_start": "23:00", "day_start": "input_datetime.day"}}
        self.assertEqual(parse_profile(data).schedule.preheat_start, Entity("input_datetime.day"))

    def test_a_house_without_rooms_needs_neither_schedule_nor_mode(self):
        self.assertEqual(parse_profile({"rail": RAIL}).rules, ("rail",))
        self.assertEqual(parse_profile({"floors": FLOORS}).rules, ("floors",))


class ValueTest(unittest.TestCase):
    def test_a_setting_is_a_number_a_time_or_an_entity(self):
        for path, written, read in (
                ("rooms.bedroom.heat_day", 21, 21),
                ("rooms.bedroom.heat_day", "input_number.day", Entity("input_number.day")),
                ("rooms.bedroom.heat_day", "sensor.plan#day", Entity("sensor.plan", "day")),
                ("schedule.preheat_start", "05:30", clock(5, 30)),
                ("schedule.preheat_start", "input_datetime.preheat", Entity("input_datetime.preheat")),
                ("schedule.precool_boost", -2, -2),
                ("floors.margin_minutes", 12.5, 12.5),
                ("water.heating.value", 2.5, 2.5),
                ("rail.low", "input_number.low", Entity("input_number.low"))):
            with self.subTest(path=path, written=written):
                value = parse_profile(changed(path, written))
                for name in path.split("."):
                    value = value[name] if name == "bedroom" else getattr(value, name)
                self.assertEqual(value, read)

    def test_the_mode_is_fixed_or_an_entity(self):
        for written, read in (("heating", Mode.HEATING), ("cooling", Mode.COOLING),
                              ("select.pump_mode", Entity("select.pump_mode"))):
            self.assertEqual(parse_profile(changed("mode", written)).mode, read)

    def test_a_time_yaml_took_for_a_number_is_refused_with_a_hint(self):
        """An older YAML reads 23:00 without quotes as 1380."""
        with self.assertRaisesRegex(ProfileError, r"schedule\.night_start.*quotes"):
            parse_profile(changed("schedule.night_start", 1380))


class DevicesTest(unittest.TestCase):
    def test_a_room_with_a_forecast(self):
        room = parse_profile(changed("rooms.bedroom.panel", "sensor.bedroom_panel")).rooms["bedroom"]
        self.assertEqual((room.air, room.panel), (Entity("sensor.bedroom_air"), Entity("sensor.bedroom_panel")))
        self.assertEqual(room.facades, (Facade(135.0, 0.7), Facade(225.0, 0.3)))
        self.assertTrue(math.isnan(room.model.error))  # nobody fitted it
        self.assertEqual(dataclasses.replace(room.model, error=0.0),
                         Model(loss=0.01, heat=1.5, sun=0.002, base=0.1, error=0.0))

    def test_a_model_without_sun_needs_no_facade(self):
        room = parse_profile(changed("rooms.bedroom.forecast", {"model": {"loss": 0.01, "heat": 1.5}})).rooms["bedroom"]
        self.assertEqual((room.facades, room.model.sun, room.model.base), ((), 0.0, 0.0))

    def test_floors(self):
        floors = parse_profile({"floors": FLOORS}).floors
        self.assertEqual((floors.cheap_start, floors.cheap_end, floors.margin_minutes), (clock(0), clock(7), 15))
        self.assertEqual(dict(floors.floors), {"bathroom": FloorProfile(
            unit="climate.bathroom_floor", probe=None, target=28)})

    def test_the_water_of_a_season_left_out_is_never_shifted(self):
        water = parse_profile({"mode": "select.pump_mode", "water": WATER}).water
        self.assertEqual(water.heating, WindowProfile(clock(0), clock(6), 3))
        self.assertEqual((water.cooling.start, water.cooling.value), (water.cooling.end, 0))

    def test_the_pump_tells_its_mode_itself_or_the_mode_of_the_house_counts(self):
        self.assertEqual(parse_profile({"mode": "select.house", "water": WATER}).water.mode, Entity("select.house"))
        own = {"mode": "select.house", "water": {**WATER, "mode": "climate.pump"}}
        self.assertEqual(parse_profile(own).water.mode, Entity("climate.pump"))

    def test_the_rail_works_without_the_air_of_a_hall(self):
        rail = parse_profile({"rail": RAIL}).rail
        self.assertEqual((rail.plug, rail.hall_temperature, rail.hall_humidity), ("switch.towel_rail", None, None))

    def test_the_weather_of_now_is_that_of_the_forecast_or_a_sensor(self):
        weather = parse_profile({"weather": {"forecast": "weather.home"}}).weather
        self.assertEqual((weather.outdoor, weather.cloud), (
            Entity("weather.home", "temperature"), Entity("weather.home", "cloud_coverage")))
        weather = parse_profile({"weather": {"forecast": "weather.home", "outdoor": "sensor.balcony"}}).weather
        self.assertEqual(weather.outdoor, Entity("sensor.balcony"))


class ShellTest(unittest.TestCase):
    def test_the_rules_are_those_that_are_described_in_the_order_of_the_core(self):
        self.assertEqual(parse_profile(changed("rail", ...)).rules, ("rooms", "floors", "water"))
        self.assertEqual(parse_profile(changed("mode", "heating")).rules, ("rooms", "floors", "water", "rail"))

    def test_the_journal_keeps_the_weather_the_sun_and_what_is_added(self):
        profile = parse_profile({**changed("mode", "heating"), "journal": {"wind": "weather.home#wind_speed"}})
        self.assertEqual(dict(profile.conditions), {
            "outdoor": Entity("weather.home", "temperature"), "cloud": Entity("weather.home", "cloud_coverage"),
            "sun_elevation": Entity("sun.sun", "elevation"), "sun_azimuth": Entity("sun.sun", "azimuth"),
            "wind": Entity("weather.home", "wind_speed")})

    def test_a_round_reads_every_entity_once(self):
        profile = parse_profile({**changed("mode", "select.pump_mode"), "journal": {"tank": "sensor.tank"}})
        self.assertEqual(len(profile.entities), len(set(profile.entities)))
        self.assertEqual(set(profile.entities), {
            "select.pump_mode", "climate.bedroom", "sensor.bedroom_air", "climate.bathroom_floor",
            "number.water_offset", "switch.towel_rail", "sensor.rail_temperature", "sensor.rail_humidity",
            "weather.home", "sun.sun", "sensor.tank"})

    def test_settings_the_air_and_the_rail_start_a_round_and_devices_do_not(self):
        data = changed("rooms.bedroom.heat_day", "input_number.day") | {"mode": "select.pump_mode"}
        self.assertEqual(set(parse_profile(data).watched), {
            "select.pump_mode", "input_number.day", "sensor.bedroom_air", "sensor.rail_temperature",
            "switch.towel_rail"})

    def test_a_pump_that_tells_its_mode_does_not_start_a_round(self):
        data = {"mode": "select.house", "water": {**WATER, "mode": "climate.pump"}}
        self.assertNotIn("climate.pump", parse_profile(data).watched)

    def test_a_rule_may_have_a_switch_of_the_user(self):
        data = {**SMALLEST, "switches": {"rooms": "input_boolean.rooms"}}
        self.assertEqual(dict(parse_profile(data).switches), {"rooms": "input_boolean.rooms"})

    def test_alerts_are_pushed_only_where_the_profile_says(self):
        self.assertIsNone(parse_profile(SMALLEST).notify)
        self.assertEqual(parse_profile({**SMALLEST, "notify": "notify.phone"}).notify, "notify.phone")


class RefusedTest(unittest.TestCase):
    def test_everything_not_understood_is_refused_with_its_place(self):
        wrong = (
            ("unknown", {}, "profile"), ("rooms", [], "rooms"), ("rooms.bedroom.heat", 20, r"rooms\.bedroom"),
            ("rooms.bedroom.unit", ..., r"rooms\.bedroom"), ("rooms.bedroom.unit", "switch.bedroom", r"bedroom\.unit"),
            ("rooms.bedroom.heat_day", ..., r"rooms\.bedroom"), ("rooms.bedroom.heat_day", 21.5, r"bedroom\.heat_day"),
            ("rooms.bedroom.heat_day", 60, r"bedroom\.heat_day"), ("rooms.bedroom.heat_day", True, r"heat_day"),
            ("rooms.bedroom.heat_day", "22", r"bedroom\.heat_day"), ("rooms.bedroom.preheat", "no", "preheat"),
            ("rooms.bedroom.air", 21, r"bedroom\.air"), ("rooms.Bed room", {}, "rooms"),
            ("rooms.bedroom.air", ..., r"bedroom\.forecast.*air"), ("weather", ..., r"bedroom\.forecast.*weather"),
            ("mode", "auto", "mode"), ("mode", ..., "mode"), ("schedule", ..., "schedule"),
            ("schedule.day_start", ..., "schedule"), ("schedule.day_start", "25:00", r"schedule\.day_start"),
            ("schedule.preheat_boost", -1, "preheat_boost"), ("schedule.precool_boost", 1, "precool_boost"),
            ("rooms.bedroom.forecast.model.loss", 0, r"forecast\.model\.loss"),
            ("rooms.bedroom.forecast.model.heat", -1, r"forecast\.model\.heat"),
            ("rooms.bedroom.forecast.model.sun", -0.1, r"forecast\.model\.sun"),
            ("rooms.bedroom.forecast.model.base", math.nan, r"forecast\.model\.base"),
            ("rooms.bedroom.forecast.model", ..., r"bedroom\.forecast"),
            ("rooms.bedroom.forecast.facades", ..., r"bedroom\.forecast"),
            ("rooms.bedroom.forecast.facades", [{"azimuth": 135, "share": 0.5}], "facades"),
            ("rooms.bedroom.forecast.facades", [{"azimuth": 400, "share": 1}], "facades"),
            ("floors.floors", {}, r"floors\.floors"), ("floors.floors.bathroom.target", 40, r"bathroom\.target"),
            ("floors.margin_minutes", -5, "margin_minutes"), ("water.offset", 3, r"water\.offset"),
            ("water.heating", ..., "water"), ("water.heating.value", 30, r"water\.heating\.value"),
            ("rail.high", 55, r"rail\.high"), ("rail.low", 45, "rail"), ("rail.plug", "light.rail", r"rail\.plug"),
            ("rail.margin", 200, r"rail\.margin"), ("weather.forecast", "sensor.weather", r"weather\.forecast"),
            ("switches", {"lamps": "input_boolean.x"}, "switches"), ("switches", {"rooms": "sensor.x"}, "switches"),
            ("notify", "light.x", "notify"), ("journal", {"outdoor": "sensor.x"}, "journal"))
        for path, value, place in wrong:
            with self.subTest(path=path, value=value), self.assertRaisesRegex(ProfileError, place):
                parse_profile(changed(path, value))

    def test_a_switch_of_a_rule_nobody_described_is_refused(self):
        with self.assertRaisesRegex(ProfileError, "switches"):
            parse_profile({**SMALLEST, "switches": {"rail": "input_boolean.rail"}})

    def test_two_regulators_on_one_unit_are_refused(self):
        rooms = {name: {"unit": "climate.same", "heat_day": 22} for name in ("bedroom", "study")}
        with self.assertRaisesRegex(ProfileError, r"climate\.same"):
            parse_profile({**SMALLEST, "rooms": rooms})
        with self.assertRaisesRegex(ProfileError, r"climate\.bathroom_floor"):
            parse_profile(changed("rooms.bedroom.unit", "climate.bathroom_floor"))

    def test_a_room_and_a_floor_of_one_name_are_refused(self):
        """The journal tells its subjects by name."""
        with self.assertRaisesRegex(ProfileError, "bedroom"):
            parse_profile({**SMALLEST, "floors": {**FLOORS, "floors": {"bedroom": FLOORS["floors"]["bathroom"]}}})
