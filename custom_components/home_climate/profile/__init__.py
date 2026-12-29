"""What one house gives the integration: its rooms, floors, heat pump, towel rail and weather, as the user writes it.

Pure: a mapping goes in, an immutable `Profile` comes out. A setting is a literal or the entity that holds it. What is
left out has no effect; anything not understood is refused with its place, never skipped: a setting that silently does
nothing could leave a device to a rule the user believes is limited.
"""
import dataclasses
import datetime
import math
import re
import types
from collections.abc import Mapping
from typing import Any

from ..climate import RULES, Mode, RailTuning
from ..forecast import Facade
from ..thermal import Model

EMPTY = types.MappingProxyType({})  # shared read-only empty mapping; no one holds the dict behind it

# The limits of the settings, also of those an entity holds: the parser refuses a literal beyond them, the snapshot
# takes such a state for missing.
ROOM_RANGE = (5, 35)  # °C, a room's setpoints: from frost protection to more than any unit is set to
FLOOR_RANGE = (5, 35)  # °C, a floor's target: a covering, wood above all, may not stand more
RAIL_RANGE = (0, RailTuning().safety)  # °C; above the core's safety limit a threshold would have no effect
PREHEAT_BOOST_RANGE = (0, 10)  # °C; a negative one would be no preheat, a larger one is a typing error
PRECOOL_BOOST_RANGE = (-10, 0)  # °C, the same for the cold
WATER_RANGE = (-10, 10)  # °C added to the leaving water; no heat pump offers a wider offset
HUMIDITY_RANGE = (0, 100)  # % of relative humidity
CLOUD_RANGE = (0, 100)  # % of the sky; the formula of the clouds has no real value below 0
MARGIN_MINUTES_RANGE = (0, 240)  # a slow floor may need hours; more would leave little of a cheap window
AZIMUTH_RANGE = (0, 360)  # degrees of the compass
SHARE_RANGE = (0, 1)  # the part of a room's glazing on one facade
SHARES_TOLERANCE = 0.015  # shares written with two digits, as three thirds of 0.33, need not add up to 1 exactly
MIDNIGHT = datetime.time()  # both ends of the window of a season without one: equal ends are no window
NOT_FITTED = math.nan  # the error of a model given as numbers: there is no fit to state it

NAME = re.compile(r"[a-z0-9]+(_[a-z0-9]+)*")  # entity ids are made of the names of rooms
ENTITY = re.compile(r"([a-z0-9_]+\.[a-z0-9_]+)(?:#(.+))?")  # "<domain>.<name>", or with "#<attribute>"
TIME = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9](:[0-5][0-9])?")

WHOLE = "profile"  # names the profile itself in a message
SECTIONS = ("mode", "schedule", "rooms", "floors", "water", "rail", "weather", "journal", "switches", "notify")
MODES = types.MappingProxyType({"heating": Mode.HEATING, "cooling": Mode.COOLING})
SWITCH_DOMAINS = ("input_boolean", "switch")  # both are `on` when they are on
# What a room does with the model it learns: has none, only shows its plan, begins the preheat by it. No word here is
# one that YAML may read as true or false.
LEARNING = NO_LEARNING, SHADOW, CONTROL = "none", "shadow", "control"


class ProfileError(ValueError):
    """A profile that cannot be used; the message names the place in it."""


@dataclasses.dataclass(frozen=True)
class Entity:
    """Where a value is read: the state of a Home Assistant entity, or one of its attributes."""

    id: str
    attribute: str | None = None

    def __str__(self) -> str:
        return self.id if self.attribute is None else f"{self.id}#{self.attribute}"


Number = int | float | Entity
Time = datetime.time | Entity


@dataclasses.dataclass(frozen=True)
class ScheduleProfile:
    """The clock of the rooms; a window that starts at day start is none."""

    night_start: Time
    day_start: Time
    preheat_start: Time
    precool_start: Time
    preheat_boost: Number  # °C added to the day setpoint inside the preheat window
    precool_boost: Number  # °C added to the cooling setpoint inside the precool window, negative


@dataclasses.dataclass(frozen=True)
class RoomProfile:
    """One room."""

    unit: str  # the climate entity whose setpoint is commanded
    heat_day: Number | None  # °C; None for a room that is only cooled
    heat_night: Number | None
    cool: Number | None  # None for a room that is only heated
    air: Entity | None  # None for a room without an air sensor
    panel: Entity  # the temperature the unit regulates by
    preheat: bool  # False: the night setpoint holds until day start
    facades: tuple[Facade, ...]
    model: Model | None  # the numbers the user gave; None without them
    learning: str = NO_LEARNING  # one of `LEARNING`
    water: Entity | None = None  # the temperature of the water in the unit, for the learned model


@dataclasses.dataclass(frozen=True)
class FloorProfile:
    """One heated floor."""

    unit: str  # its thermostat, a climate entity
    probe: Entity | None  # the temperature in the floor; None: the thermostat's own
    target: Number  # °C at the end of the cheap window


@dataclasses.dataclass(frozen=True)
class FloorsProfile:
    """The heated floors and the cheap window they share."""

    cheap_start: Time
    cheap_end: Time
    margin_minutes: Number  # how long before the end of the window a floor should be ready
    floors: Mapping[str, FloorProfile]


@dataclasses.dataclass(frozen=True)
class WindowProfile:
    """The water offset of one season."""

    start: Time
    end: Time
    value: Number  # °C added to the leaving water


@dataclasses.dataclass(frozen=True)
class WaterProfile:
    """The heat pump's leaving-water offset."""

    offset: str  # the number entity that is commanded
    mode: Mode | Entity  # the pump's own mode, or that of the house
    heating: WindowProfile
    cooling: WindowProfile


@dataclasses.dataclass(frozen=True)
class RailProfile:
    """The towel rail: its plug, the sensor on it, the hall to compare with and its thresholds."""

    plug: str  # the switch entity that is commanded
    temperature: Entity
    humidity: Entity
    hall_temperature: Entity | None
    hall_humidity: Entity | None
    low: Number
    high: Number
    margin: Number
    margin_warm: Number
    fallback: Number


@dataclasses.dataclass(frozen=True)
class WeatherProfile:
    """The weather."""

    forecast: str  # the weather entity whose hourly forecast is fetched
    outdoor: Entity  # °C now
    cloud: Entity  # % of the sky now


SUN = types.MappingProxyType({  # Home Assistant's own entity, so it is not asked for
    "sun_elevation": Entity("sun.sun", "elevation"), "sun_azimuth": Entity("sun.sun", "azimuth")})
OWN_CONDITIONS = ("outdoor", "cloud", *SUN)  # the names the journal gives by itself


@dataclasses.dataclass(frozen=True)
class Profile:
    """One house; the default is a house nobody described. The field of a rule has the name of the rule."""

    mode: Mode | Entity | None = None
    schedule: ScheduleProfile | None = None
    rooms: Mapping[str, RoomProfile] = EMPTY
    floors: FloorsProfile | None = None
    water: WaterProfile | None = None
    rail: RailProfile | None = None
    weather: WeatherProfile | None = None
    journal: Mapping[str, Entity] = EMPTY  # conditions the journal of episodes keeps beside its own
    switches: Mapping[str, str] = EMPTY  # rule -> the user's entity that lets its commands be executed
    notify: str | None = None  # the action alerts are pushed through

    @property
    def rules(self) -> tuple[str, ...]:
        """The rules that are described, in the order of the core."""
        return tuple(rule for rule in RULES if getattr(self, rule))

    @property
    def own_switches(self) -> tuple[str, ...]:
        """The rules the user gave no switch: the integration makes one for each."""
        return tuple(rule for rule in self.rules if rule not in self.switches)

    @property
    def shown_rooms(self) -> tuple[str, ...]:
        """The rooms with entities of their own: those regulated by their air."""
        return tuple(name for name, room in self.rooms.items() if room.air is not None)

    @property
    def forecast_rooms(self) -> dict[str, RoomProfile]:
        """The rooms whose preheat is computed, by the user's model or by a learned one."""
        return {name: room for name, room in self.rooms.items() if room.model is not None} | self.learning_rooms

    @property
    def learning_rooms(self) -> dict[str, RoomProfile]:
        """The rooms that learn a model of their own."""
        return {name: room for name, room in self.rooms.items() if room.learning != NO_LEARNING}

    @property
    def conditions(self) -> dict[str, Entity]:
        """What the journal of episodes keeps of the moment, by name."""
        weather = {} if self.weather is None else {"outdoor": self.weather.outdoor, "cloud": self.weather.cloud}
        return {**weather, **SUN, **self.journal}

    @property
    def watched(self) -> tuple[str, ...]:
        """The entities whose change starts a round: the mode, the settings, the air of the rooms, and the towel
        rail's temperature and plug (its safety limit must not wait for the clock)."""
        read = [self.mode]
        if self.schedule is not None:
            read += vars(self.schedule).values()
        for room in self.rooms.values():
            read += room.heat_day, room.heat_night, room.cool, room.air
        if self.floors is not None:
            read += self.floors.cheap_start, self.floors.cheap_end, self.floors.margin_minutes
            read += (floor.target for floor in self.floors.floors.values())
        if self.water is not None:
            read += *vars(self.water.heating).values(), *vars(self.water.cooling).values()
        if self.rail is not None:
            rail = self.rail
            read += rail.low, rail.high, rail.margin, rail.margin_warm, rail.fallback, rail.temperature, rail.plug
        return _ids(read)

    @property
    def entities(self) -> tuple[str, ...]:
        """Everything a round reads, each entity once."""
        read = [*self.watched]
        for room in self.rooms.values():
            read += room.panel, room.unit, room.water
        if self.floors is not None:
            for floor in self.floors.floors.values():
                read += floor.unit, floor.probe
        if self.water is not None:
            read += self.water.offset, self.water.mode
        if self.rail is not None:
            read += self.rail.humidity, self.rail.hall_temperature, self.rail.hall_humidity
        return _ids([*read, *self.conditions.values()])


def _ids(read) -> tuple[str, ...]:
    """The entity ids among these, each once; a device is a plain id, a literal is none."""
    return tuple(dict.fromkeys(
        value.id if isinstance(value, Entity) else value for value in read if isinstance(value, (Entity, str))))


def parse_profile(data: Any) -> Profile:
    """The profile of the mapping the user wrote, None for none; ProfileError on anything not understood."""
    sections = _fields(WHOLE, {} if data is None else data, optional=SECTIONS)
    mode = _mode("mode", sections["mode"]) if "mode" in sections else None
    schedule = _read_schedule(sections["schedule"]) if "schedule" in sections else None
    weather = _read_weather(sections["weather"]) if "weather" in sections else None
    rooms = _read_named("rooms", sections["rooms"], _read_room) if "rooms" in sections else EMPTY
    if rooms:
        for section, value in (("mode", mode), ("schedule", schedule)):
            if value is None:
                raise ProfileError(f"{section}: missing, the rooms need it")
    computed = [*Profile(rooms=rooms).forecast_rooms]
    if weather is None and computed:
        raise ProfileError(f"rooms.{computed[0]}.forecast: needs the section weather")
    profile = Profile(
        mode=mode, schedule=schedule, rooms=rooms, weather=weather,
        floors=_read_floors(sections["floors"]) if "floors" in sections else None,
        water=_read_water(sections["water"], mode) if "water" in sections else None,
        rail=_read_rail(sections["rail"]) if "rail" in sections else None,
        journal=_read_journal(sections.get("journal", {})), switches=_read_switches(sections.get("switches", {})),
        notify=_device("notify", sections["notify"], "notify") if "notify" in sections else None)
    unused = [rule for rule in profile.switches if rule not in profile.rules]
    if unused:
        raise ProfileError(f"switches: {', '.join(unused)} is not described in the profile")
    if profile.floors is not None:
        _refuse_shared(rooms, profile.floors.floors)
    return profile


def _read_schedule(section):
    place = "schedule"
    fields = _fields(place, section, required=("night_start", "day_start"),
                     optional=("preheat_start", "precool_start", "preheat_boost", "precool_boost"))
    times = {name: _time(f"{place}.{name}", fields.get(name, fields["day_start"]))
             for name in ("night_start", "day_start", "preheat_start", "precool_start")}
    return ScheduleProfile(
        **times, preheat_boost=_whole(f"{place}.preheat_boost", fields.get("preheat_boost", 0), PREHEAT_BOOST_RANGE),
        precool_boost=_whole(f"{place}.precool_boost", fields.get("precool_boost", 0), PRECOOL_BOOST_RANGE))


def _read_room(place, section):
    fields = _fields(place, section, required=("unit",), optional=(
        "heat_day", "heat_night", "cool", "air", "panel", "preheat", "forecast"))
    if "heat_day" not in fields and ("cool" not in fields or "heat_night" in fields):
        raise ProfileError(f"{place}: missing heat_day, or cool for a room that is only cooled")
    unit = _device(f"{place}.unit", fields["unit"], "climate")
    setpoints = {name: _whole(f"{place}.{name}", fields[name], ROOM_RANGE)
                 for name in ("heat_day", "heat_night", "cool") if name in fields}
    heat_day = setpoints.get("heat_day")
    preheat = fields.get("preheat", True)
    if not isinstance(preheat, bool):
        raise ProfileError(f"{place}.preheat: {preheat!r} is neither true nor false")
    forecast = {"facades": (), "model": None}
    if "forecast" in fields:
        forecast = _read_forecast(f"{place}.forecast", fields["forecast"])
        for needed in ("air", "heat_day"):
            if needed not in fields:
                raise ProfileError(f"{place}.forecast: needs {needed} of the room")
    return RoomProfile(
        unit=unit, heat_day=heat_day, heat_night=setpoints.get("heat_night", heat_day), cool=setpoints.get("cool"),
        air=_optional_entity(place, fields, "air"),
        panel=_optional_entity(place, fields, "panel") or Entity(unit, "current_temperature"),
        preheat=preheat, **forecast)


def _read_forecast(place, section):
    """The fields of a room that tell how its preheat is computed; the sun of a model needs a facade to fall on."""
    fields = _fields(place, section, optional=("model", "facades", "learning", "water"))
    learning = fields.get("learning", SHADOW)
    if learning not in LEARNING:
        raise ProfileError(f"{place}.learning: {learning!r} is none of {', '.join(LEARNING)}")
    model = _read_model(f"{place}.model", fields["model"]) if "model" in fields else None
    if model is None and learning == NO_LEARNING:
        raise ProfileError(f"{place}: missing model, a room that does not learn needs it")
    facades = tuple(_read_facade(f"{place}.facades", facade)
                    for facade in _list(f"{place}.facades", fields.get("facades", [])))
    if facades and not math.isclose(sum(facade.share for facade in facades), 1, abs_tol=SHARES_TOLERANCE):
        raise ProfileError(f"{place}.facades: the shares do not add up to 1")
    if model is not None and model.sun and not facades:
        raise ProfileError(f"{place}: missing facades, a model with sun needs them")
    return {"facades": facades, "model": model, "learning": learning, "water": _optional_entity(place, fields, "water")}


def _read_model(place, section):
    numbers = _fields(place, section, required=("loss", "heat"), optional=("sun", "base"))
    return Model(
        loss=_coefficient(f"{place}.loss", numbers["loss"], above=0),
        heat=_coefficient(f"{place}.heat", numbers["heat"], above=0),
        sun=_coefficient(f"{place}.sun", numbers.get("sun", 0.0), least=0),
        base=_coefficient(f"{place}.base", numbers.get("base", 0.0)), error=NOT_FITTED)


def _read_facade(place, section):
    fields = _fields(place, section, required=("azimuth", "share"))
    return Facade(azimuth=float(_number(f"{place}.azimuth", fields["azimuth"], AZIMUTH_RANGE)),
                  share=float(_number(f"{place}.share", fields["share"], SHARE_RANGE)))


def _read_floors(section):
    place = "floors"
    fields = _fields(place, section, required=("cheap_start", "cheap_end", "margin_minutes", "floors"))
    return FloorsProfile(
        cheap_start=_time(f"{place}.cheap_start", fields["cheap_start"]),
        cheap_end=_time(f"{place}.cheap_end", fields["cheap_end"]),
        margin_minutes=_setting(f"{place}.margin_minutes", fields["margin_minutes"], MARGIN_MINUTES_RANGE),
        floors=_read_named(f"{place}.floors", fields["floors"], _read_floor))


def _read_floor(place, section):
    fields = _fields(place, section, required=("unit", "target"), optional=("probe",))
    return FloorProfile(
        unit=_device(f"{place}.unit", fields["unit"], "climate"), probe=_optional_entity(place, fields, "probe"),
        target=_whole(f"{place}.target", fields["target"], FLOOR_RANGE))


def _read_water(section, house_mode):
    place = "water"
    fields = _fields(place, section, required=("offset",), optional=("mode", "heating", "cooling"))
    if "heating" not in fields and "cooling" not in fields:
        raise ProfileError(f"{place}: missing heating or cooling, the window of a season")
    mode = _mode(f"{place}.mode", fields["mode"]) if "mode" in fields else house_mode
    if mode is None:
        raise ProfileError(f"{place}: missing mode, and the profile has none for the house")
    windows = {season: _read_window(f"{place}.{season}", fields[season]) if season in fields
               else WindowProfile(MIDNIGHT, MIDNIGHT, 0) for season in ("heating", "cooling")}
    return WaterProfile(offset=_device(f"{place}.offset", fields["offset"], "number"), mode=mode, **windows)


def _read_window(place, section):
    fields = _fields(place, section, required=("start", "end", "value"))
    return WindowProfile(start=_time(f"{place}.start", fields["start"]), end=_time(f"{place}.end", fields["end"]),
                         value=_setting(f"{place}.value", fields["value"], WATER_RANGE))


def _read_rail(section):
    place = "rail"
    limits = {"low": RAIL_RANGE, "high": RAIL_RANGE, "margin": HUMIDITY_RANGE, "margin_warm": HUMIDITY_RANGE,
              "fallback": HUMIDITY_RANGE}
    fields = _fields(place, section, required=("plug", "temperature", "humidity", *limits),
                     optional=("hall_temperature", "hall_humidity"))
    thresholds = {name: _setting(f"{place}.{name}", fields[name], limit) for name, limit in limits.items()}
    low, high = thresholds["low"], thresholds["high"]
    if not isinstance(low, Entity) and not isinstance(high, Entity) and low >= high:
        raise ProfileError(f"{place}: low {low} is not below high {high}")
    return RailProfile(
        plug=_device(f"{place}.plug", fields["plug"], "switch"),
        temperature=_entity(f"{place}.temperature", fields["temperature"]),
        humidity=_entity(f"{place}.humidity", fields["humidity"]),
        hall_temperature=_optional_entity(place, fields, "hall_temperature"),
        hall_humidity=_optional_entity(place, fields, "hall_humidity"), **thresholds)


def _read_weather(section):
    place = "weather"
    fields = _fields(place, section, required=("forecast",), optional=("outdoor", "cloud"))
    forecast = _device(f"{place}.forecast", fields["forecast"], "weather")
    return WeatherProfile(
        forecast=forecast, outdoor=_optional_entity(place, fields, "outdoor") or Entity(forecast, "temperature"),
        cloud=_optional_entity(place, fields, "cloud") or Entity(forecast, "cloud_coverage"))


def _read_journal(section):
    conditions = {}
    for name, value in _mapping("journal", section).items():
        place = f"journal.{_name('journal', name)}"
        if name in OWN_CONDITIONS:
            raise ProfileError(f"{place}: the journal keeps this by itself, choose another name")
        conditions[name] = _entity(place, value)
    return types.MappingProxyType(conditions)


def _read_switches(section):
    return types.MappingProxyType({rule: _device(f"switches.{rule}", value, *SWITCH_DOMAINS)
                                   for rule, value in _fields("switches", section, optional=RULES).items()})


def _refuse_shared(rooms, floors):
    """Two regulators on one unit fight, and the journal tells its subjects by name."""
    units = {room.unit: f"rooms.{name}" for name, room in rooms.items()}
    for name, floor in floors.items():
        if name in rooms:
            raise ProfileError(f"floors.floors.{name}: a room has this name too")
        if floor.unit in units:
            raise ProfileError(f"floors.floors.{name}.unit: {floor.unit} is already the unit of {units[floor.unit]}")


def _read_named(place, section, read):
    """What a section lists by name, at least one, each with a unit of its own."""
    if not _mapping(place, section):
        raise ProfileError(f"{place}: nothing is listed")
    made, units = {}, {}
    for name, fields in section.items():
        at = f"{place}.{_name(place, name)}"
        made[name] = read(at, fields)
        unit = made[name].unit
        if unit in units:
            raise ProfileError(f"{at}.unit: {unit} is already the unit of {units[unit]}")
        units[unit] = at
    return types.MappingProxyType(made)


def _mapping(place, value):
    if not isinstance(value, Mapping):
        raise ProfileError(f"{place}: {value!r} is not a mapping of keys to values")
    return value


def _fields(place, value, required=(), optional=()):
    """A mapping with all of the required keys and none but the listed ones."""
    unknown = [str(key) for key in _mapping(place, value) if key not in (*required, *optional)]
    if unknown:
        raise ProfileError(f"{place}: unknown key {', '.join(unknown)}; known: {', '.join((*required, *optional))}")
    missing = [key for key in required if key not in value]
    if missing:
        raise ProfileError(f"{place}: missing {', '.join(missing)}")
    return value


def _list(place, value):
    if not isinstance(value, list):
        raise ProfileError(f"{place}: {value!r} is not a list")
    return value


def _name(place, value):
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise ProfileError(f"{place}: {value!r} is not a name; write small letters, digits and single underscores")
    return value


def _entity(place, value):
    match = ENTITY.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        raise ProfileError(f"{place}: {value!r} is not an entity, as sensor.hall or weather.home#temperature")
    return Entity(*match.groups())


def _optional_entity(place, fields, name):
    return _entity(f"{place}.{name}", fields[name]) if name in fields else None


def _device(place, value, *domains):
    """The id of an entity that is commanded, or of an action: of one of these domains, without an attribute."""
    entity = _entity(place, value)
    if entity.attribute is not None or entity.id.split(".")[0] not in domains:
        raise ProfileError(f"{place}: {value!r} is not of {' or '.join(domains)}, as {domains[0]}.name")
    return entity.id


def _mode(place, value):
    if value in tuple(MODES):
        return MODES[value]
    if not isinstance(value, str) or not ENTITY.fullmatch(value):
        raise ProfileError(f"{place}: {value!r} is neither {' nor '.join(MODES)} nor an entity that tells it")
    return _entity(place, value)


def _time(place, value):
    """A clock time or the entity that holds it."""
    if isinstance(value, str) and TIME.fullmatch(value):
        return datetime.time.fromisoformat(value)
    if isinstance(value, str) and ENTITY.fullmatch(value):
        return _entity(place, value)
    raise ProfileError(f'{place}: {value!r} is neither a time nor an entity; write a time in quotes, as "07:00"')


def _number(place, value, limits):
    lowest, highest = limits
    if type(value) not in (int, float) or not lowest <= value <= highest:  # `type`: a bool is an int too
        raise ProfileError(f"{place}: {value!r} is not a number from {lowest:g} to {highest:g}")
    return value


def _setting(place, value, limits):
    """A number or the entity that holds it."""
    return _entity(place, value) if isinstance(value, str) else _number(place, value, limits)


def _whole(place, value, limits):
    """A whole number or the entity that holds it; a fraction is refused, the core would cut it off."""
    if type(value) is float:
        raise ProfileError(f"{place}: {value!r} is not a whole number")
    return _setting(place, value, limits)


def _coefficient(place, value, above=-math.inf, least=-math.inf):
    """A finite number of a room's model."""
    if type(value) not in (int, float) or not math.isfinite(value) or not value > above or not value >= least:
        limit = f" above {above}" if math.isfinite(above) else f" of at least {least}" if math.isfinite(least) else ""
        raise ProfileError(f"{place}: {value!r} is not a number{limit}")
    return float(value)
