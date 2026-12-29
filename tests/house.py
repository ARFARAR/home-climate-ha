"""An invented house in Berlin: its profile as a user would write it, and a plausible state of every entity in it.

Four rooms: two with an air sensor and a forecast, one with an air sensor only, one with neither. Two heated floors, one
with a probe. A heat pump, a towel rail. Some settings are literals, some are entities; `ASKED` is the same house with
every setting in an entity.
"""
from home_climate.profile import parse_profile
from home_climate.snapshot import Seen

LOW, HIGH = 16, 26  # °C, the range of every unit
AIR_AGE = 42.0  # seconds
WEATHER, SUN = "weather.home", "sun.sun"

HOUSE = {
    "mode": "select.season",
    "schedule": {"night_start": "23:00", "day_start": "input_datetime.day_start", "preheat_start": "05:30",
                 "precool_start": "input_datetime.precool_start", "preheat_boost": 3,
                 "precool_boost": "input_number.precool_boost"},
    "rooms": {
        "bedroom": {"unit": "climate.bedroom", "heat_day": 22, "heat_night": 18, "cool": 25,
                    "air": "sensor.bedroom_air",
                    "forecast": {"facades": [{"azimuth": 90, "share": 1}],
                                 "model": {"loss": 0.01, "heat": 1.5, "sun": 0.002}}},
        "living_room": {"unit": "climate.living_room", "heat_day": "input_number.living_day",
                        "heat_night": "input_number.living_night", "cool": "input_number.living_cool",
                        "air": "sensor.living_room_air", "panel": "sensor.living_room_panel",
                        "forecast": {"facades": [{"azimuth": 180, "share": 0.6}, {"azimuth": 270, "share": 0.4}],
                                     "model": {"loss": 0.0125, "heat": 1.2, "sun": 0.001, "base": 0}}},
        "nursery": {"unit": "climate.nursery", "heat_day": 21, "air": "sensor.nursery_air"},
        "study": {"unit": "climate.study", "heat_day": 23, "heat_night": 18, "cool": 20, "panel": "sensor.study_panel",
                  "preheat": False},
    },
    "floors": {
        "cheap_start": "00:00", "cheap_end": "input_datetime.cheap_end", "margin_minutes": 20,
        "floors": {"bathroom_floor": {"unit": "climate.bathroom_floor", "probe": "sensor.bathroom_floor",
                                      "target": "input_number.bathroom_floor"},
                   "hall_floor": {"unit": "climate.hall_floor", "target": 29}}},
    "water": {"offset": "number.water_offset", "mode": "climate.heat_pump",
              "heating": {"start": "02:00", "end": "07:00", "value": "input_number.night_offset"},
              "cooling": {"start": "input_datetime.night_cooling", "end": "06:00", "value": -2}},
    "rail": {"plug": "switch.towel_rail", "temperature": "sensor.rail_temperature", "humidity": "sensor.rail_humidity",
             "hall_temperature": "sensor.living_room_air", "hall_humidity": "sensor.living_room_humidity",
             "low": 30, "high": "input_number.rail_high", "margin": 12, "margin_warm": 18, "fallback": 65},
    "weather": {"forecast": WEATHER, "outdoor": "sensor.balcony"},
    "journal": {"wind": "weather.home#wind_speed", "tank": "sensor.tank", "humidity": "sensor.living_room_humidity"},
    "notify": "notify.phone",
}
PROFILE = parse_profile(HOUSE)

# The settings HOUSE has as literals: where each is, the entity that holds it in ASKED, and what that shows.
LITERALS = (
    ("schedule.night_start", "input_datetime.night_start", "23:00:00"),
    ("schedule.preheat_start", "input_datetime.preheat_start", "05:30:00"),
    ("schedule.preheat_boost", "input_number.preheat_boost", "3.0"),
    ("rooms.bedroom.heat_day", "input_number.bedroom_day", "22.0"),
    ("rooms.bedroom.heat_night", "input_number.bedroom_night", "18.0"),
    ("rooms.bedroom.cool", "input_number.bedroom_cool", "25.0"),
    ("rooms.nursery.heat_day", "input_number.nursery_day", "21.0"),
    ("rooms.study.heat_day", "input_number.study_day", "23.0"),
    ("rooms.study.heat_night", "input_number.study_night", "18.0"),
    ("rooms.study.cool", "input_number.study_cool", "20.0"),
    ("floors.cheap_start", "input_datetime.cheap_start", "00:00:00"),
    ("floors.margin_minutes", "input_number.floor_margin", "20.0"),
    ("floors.floors.hall_floor.target", "input_number.hall_floor", "29.0"),
    ("water.heating.start", "input_datetime.night_heating", "02:00:00"),
    ("water.heating.end", "input_datetime.night_heating_end", "07:00:00"),
    ("water.cooling.end", "input_datetime.night_cooling_end", "06:00:00"),
    ("water.cooling.value", "input_number.night_offset_cooling", "-2.0"),
    ("rail.low", "input_number.rail_low", "30.0"),
    ("rail.margin", "input_number.rail_margin", "12.0"),
    ("rail.margin_warm", "input_number.rail_margin_warm", "18.0"),
    ("rail.fallback", "input_number.rail_fallback", "65.0"),
)
# Every setting that is a number: where it is, its entity in ASKED, the lowest and the highest value it takes. Written
# out here, not taken from the code: these are the limits the user is promised.
LIMITS = (
    ("rooms.study.heat_day", "input_number.study_day", 5, 35),
    ("rooms.study.heat_night", "input_number.study_night", 5, 35),
    ("rooms.study.cool", "input_number.study_cool", 5, 35),
    ("schedule.preheat_boost", "input_number.preheat_boost", 0, 10),
    ("schedule.precool_boost", "input_number.precool_boost", -10, 0),
    ("floors.floors.hall_floor.target", "input_number.hall_floor", 5, 35),
    ("floors.margin_minutes", "input_number.floor_margin", 0, 240),
    ("water.heating.value", "input_number.night_offset", -10, 10),
    ("water.cooling.value", "input_number.night_offset_cooling", -10, 10),
    ("rail.low", "input_number.rail_low", 0, 50), ("rail.high", "input_number.rail_high", 0, 50),
    ("rail.margin", "input_number.rail_margin", 0, 100), ("rail.margin_warm", "input_number.rail_margin_warm", 0, 100),
    ("rail.fallback", "input_number.rail_fallback", 0, 100),
)


def with_value(data, path, value):
    """A copy of the profile's mapping with the value at `path` ("rooms.study.cool")."""
    name, _, rest = path.partition(".")
    return {**data, name: with_value(data[name], rest, value) if rest else value}


def asked():
    """The mapping of the house with every setting in an entity."""
    data = HOUSE
    for path, entity, _shown in LITERALS:
        data = with_value(data, path, entity)
    return data


ASKED = parse_profile(asked())


def seen(state, age=0.0, **attributes):
    return Seen(str(state), attributes, age)


def states(**changes):
    """Every entity of the house, also those only ASKED has; `changes` maps an entity id to a Seen or to None."""
    result = {
        "select.season": seen("heating"),
        "input_datetime.day_start": seen("07:00:00"), "input_datetime.precool_start": seen("04:00:00"),
        "input_number.precool_boost": seen("-2.0"),
        "input_number.living_day": seen("23.0"), "input_number.living_night": seen("18.0"),
        "input_number.living_cool": seen("20.0"),
        "sensor.bedroom_air": seen("21.4", AIR_AGE), "sensor.living_room_air": seen("23.71", AIR_AGE),
        "sensor.nursery_air": seen("20.9", AIR_AGE),
        "sensor.living_room_panel": seen("22.9099998474121"), "sensor.study_panel": seen("22.9099998474121"),
        "input_datetime.cheap_end": seen("07:00:00"), "input_number.bathroom_floor": seen("31.0"),
        "sensor.bathroom_floor": seen("25.4"),
        "climate.bathroom_floor": seen("off", temperature=30, current_temperature=27.5, max_temp=35),
        "climate.hall_floor": seen("off", temperature=30, current_temperature=27.5, max_temp=35),
        "climate.heat_pump": seen("heat"), "number.water_offset": seen("4.0", min=-10, max=10),
        "input_number.night_offset": seen("4.0"), "input_datetime.night_cooling": seen("00:00:00"),
        "switch.towel_rail": Seen("off", {}, 5.0, 86400.0), "input_number.rail_high": seen("40.0"),
        "sensor.rail_temperature": seen("25.5", 10.0), "sensor.rail_humidity": seen("75.0", 20.0),
        "sensor.living_room_humidity": seen("41.0"),
        WEATHER: seen("sunny", temperature=11.0, wind_speed=12.5, cloud_coverage=80), "sensor.balcony": seen("9.0"),
        SUN: seen("above_horizon", elevation=20.5, azimuth=180.0), "sensor.tank": seen("48.0"),
        **{f"climate.{room}": seen("heat", temperature=16, current_temperature=22.3, min_temp=LOW, max_temp=HIGH)
           for room in PROFILE.rooms},
        **{entity: seen(shown) for _path, entity, shown in LITERALS},
    }
    return {entity: value for entity, value in {**result, **changes}.items() if value is not None}
