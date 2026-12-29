"""Values the climate core works on: snapshot, memory, commands and report. Everything here is immutable."""
import dataclasses
import datetime
import enum
import types
from collections.abc import Mapping

EMPTY = types.MappingProxyType({})  # shared read-only empty mapping; no one holds the dict behind it


class Mode(enum.Enum):
    """What the heat pump makes."""

    HEATING = "heating"
    COOLING = "cooling"


@dataclasses.dataclass(frozen=True)
class Reading:
    """A sensor's value and how old it is."""

    value: float
    age: float  # seconds


@dataclasses.dataclass(frozen=True)
class Unit:
    """What the AC unit of a room reports."""

    setpoint: float | None  # °C
    low: float  # °C, the unit's own setpoint range
    high: float


@dataclasses.dataclass(frozen=True)
class Room:
    """One room: the user's setpoints and what its devices report."""

    heat_day: int | None  # °C; None when the user's number is missing
    heat_night: int | None
    cool: int | None
    preheat: bool  # False: the night setpoint holds until day start
    air: Reading | None  # None for a room without an air sensor
    panel: float | None  # °C on the wall panel the unit regulates by
    unit: Unit | None  # None when the unit is unreachable
    preheat_start: datetime.time | None = None  # computed from the forecast; None leaves the user's alone
    preheat_waits: bool = False  # True: that computation says there is time, a preheat it began too early is put off


@dataclasses.dataclass(frozen=True)
class Tuning:
    """Numbers of the air thermostat."""

    hysteresis: float = 0.2  # °C below target that starts a call; above the noise of the air sensor
    dwell: float = 600.0  # seconds between two changes of a call; spares the unit short runs
    push: int = 2  # °C from the panel to a moved setpoint; the unit then neither stops nor starts by itself
    margin: int = 1  # °C from the panel at which a setpoint still counts as clearly beyond it
    stale: float = 7200.0  # seconds; a sensor that reports only changes may be silent this long in steady air


@dataclasses.dataclass(frozen=True)
class FloorUnit:
    """What the thermostat of a floor reports."""

    on: bool
    setpoint: float | None  # °C
    high: float  # °C, the top of the thermostat's own range


@dataclasses.dataclass(frozen=True)
class Floor:
    """One heated floor."""

    target: float | None  # °C at the end of the cheap window; None when the user's number is missing
    value: float | None  # °C in the floor
    unit: FloorUnit | None  # None when the thermostat is unreachable


@dataclasses.dataclass(frozen=True)
class FloorTuning:
    """Numbers of the floors' start and of the learned rate."""

    rate: float = 3.0  # °C per hour before anything was learned
    fallback_hours: float = 4.0  # heating time of a floor without a reading; a cold floor makes it in this
    min_rise: float = 3.0  # °C; a smaller rise is mostly the probe's own step and lag
    min_learn_seconds: float = 900.0  # a shorter run says more about the lag of the probe than about the floor
    rate_min: float = 0.5  # °C per hour; a slower floor would need more than any window has
    rate_max: float = 10.0  # °C per hour; faster than the heating mat can be
    learn_weight: float = 0.5  # share of the last run in the new rate; one odd night moves it only halfway


@dataclasses.dataclass(frozen=True)
class FloorSettings:
    """The user's cheap window."""

    cheap_start: datetime.time
    cheap_end: datetime.time
    margin_minutes: float  # how long before the end of the window the floor should be ready
    tuning: FloorTuning = FloorTuning()


@dataclasses.dataclass(frozen=True)
class WaterWindow:
    """The user's window and offset of one season."""

    start: datetime.time
    end: datetime.time
    value: float  # °C added to the leaving water


@dataclasses.dataclass(frozen=True)
class WaterSettings:
    heating: WaterWindow
    cooling: WaterWindow


@dataclasses.dataclass(frozen=True)
class Water:
    """What the heat pump reports of its leaving water."""

    mode: Mode | None  # the pump's own; None when it is unknown or neither
    offset: float | None  # °C; None when the pump is unreachable
    low: float | None  # °C, the range of the offset; known whenever the offset is
    high: float | None


@dataclasses.dataclass(frozen=True)
class RailTuning:
    """Limits of the towel rail."""

    safety: float = 50.0  # °C; hot to the touch: off from here, whatever the upper temperature is set to
    stale: float = 3600.0  # seconds without a report after which the sensor is not trusted to stop the heating
    max_on: float = 7200.0  # seconds; the longest run in one go, in case the sensor lies off the rail
    rest: float = 1800.0  # seconds off between two runs; lets the sensor show the damp of the towel again


@dataclasses.dataclass(frozen=True)
class RailSettings:
    """The user's thresholds of the towel rail."""

    low: float  # °C; not switched on when warmer
    high: float  # °C; switched off from here
    margin: float  # % of humidity above the hall's that is wet
    margin_warm: float  # the same for the reading converted to the hall's temperature
    fallback: float  # % above which it is wet when the hall's humidity is unknown
    tuning: RailTuning = RailTuning()


@dataclasses.dataclass(frozen=True)
class Rail:
    """The towel rail: the sensor on it, the hall to compare with and the plug that heats it."""

    temperature: Reading | None
    humidity: Reading | None
    hall_temperature: float | None
    hall_humidity: float | None
    on: bool | None  # None when the plug is unreachable
    changed_ago: float | None  # seconds since the plug last changed


@dataclasses.dataclass(frozen=True)
class Settings:
    """The user's schedule. A group is None when a number or time of it is missing: its rule then starts nothing and
    ends what it can no longer end in time."""

    night_start: datetime.time
    day_start: datetime.time  # also the end of the preheat and the precool
    preheat_start: datetime.time
    precool_start: datetime.time
    preheat_boost: int  # °C added to the day setpoint inside the user's preheat window
    precool_boost: int  # °C added to the cooling setpoint, negative
    tuning: Tuning = Tuning()
    floors: FloorSettings | None = None
    water: WaterSettings | None = None
    rail: RailSettings | None = None
    missing: str | None = None  # what the times and boosts above lack: they mean nothing then, no room is decided


@dataclasses.dataclass(frozen=True)
class Snapshot:
    """All the core is told about this moment."""

    now: datetime.datetime  # local wall clock
    mode: Mode | None  # None when the pump's mode is unknown
    settings: Settings
    rooms: Mapping[str, Room]
    floors: Mapping[str, Floor] = EMPTY
    water: Water | None = None  # None for a house without the pump
    rail: Rail | None = None  # None for a house without the rail


@dataclasses.dataclass(frozen=True)
class RoomMemory:
    """What the rooms rule remembers of a room."""

    call: bool = False  # the room asks for heat, or for cold in cooling
    since: datetime.datetime | None = None  # when the call last changed
    offset: int = 0  # °C from the target to the setpoint of the unit
    preheat_until: datetime.datetime | None = None  # the day start that ends a preheat that has begun


# The states of a floor, plain strings because the memory is stored and shown as JSON.
IDLE = "idle"  # not switched on by us
HEATING = "heating"  # switched on by us, on the way to the target
DONE = "done"  # reached the target; the thermostat holds it until the window ends
STOPPING = "stopping"  # the window is over; until the thermostat is seen off


@dataclasses.dataclass(frozen=True)
class FloorMemory:
    """What the floors rule remembers of a floor."""

    state: str = IDLE
    started: datetime.datetime | None = None  # the run: when and at what reading it began
    start_value: float | None = None
    peak: float | None = None  # the highest reading of the run
    peak_at: datetime.datetime | None = None  # when it was first seen
    rate: float | None = None  # °C per hour learned; None before the first lesson
    inside: bool = False  # the previous call was inside the cheap window


@dataclasses.dataclass(frozen=True)
class WaterMemory:
    """What the water rule remembers of the pump."""

    last_offset: float | None = None  # °C, the last one seen
    alerted: bool = False  # the user was told that it may be stuck


@dataclasses.dataclass(frozen=True)
class Memory:
    """What the core carries from one call to the next."""

    rooms: Mapping[str, RoomMemory] = EMPTY
    floors: Mapping[str, FloorMemory] = EMPTY
    water: WaterMemory = WaterMemory()


@dataclasses.dataclass(frozen=True)
class SetRoomSetpoint:
    """Give the unit of the room this setpoint."""

    rule: str
    room: str
    degrees: int


@dataclasses.dataclass(frozen=True)
class SetFloor:
    """Switch the floor on with this setpoint, or off."""

    rule: str
    floor: str
    on: bool
    degrees: int | None = None  # None when switched off


@dataclasses.dataclass(frozen=True)
class SetWaterOffset:
    """Give the pump this offset of the leaving water."""

    rule: str
    value: float


@dataclasses.dataclass(frozen=True)
class SetRail:
    """Switch the plug of the towel rail."""

    rule: str
    on: bool


@dataclasses.dataclass(frozen=True)
class Alert:
    """Tell the user; `key` names the alert for its `ClearAlert`."""

    rule: str
    key: str
    title: str
    message: str


@dataclasses.dataclass(frozen=True)
class ClearAlert:
    """Take the alert back."""

    rule: str
    key: str


Command = SetRoomSetpoint | SetFloor | SetWaterOffset | SetRail | Alert | ClearAlert


@dataclasses.dataclass(frozen=True)
class RoomReport:
    """What was decided for a room and why."""

    target: int | None  # °C; None when it cannot be computed
    call: bool  # after this decision; False for a room without an air sensor
    by_air: bool  # the air thermostat shaped the setpoint
    setpoint: int | None  # °C wanted for the unit; None when skipped
    skipped: str | None  # why the room got no decision


@dataclasses.dataclass(frozen=True)
class FloorReport:
    """What was decided for a floor and why."""

    target: int | None  # °C; None when skipped
    state: str  # after this decision
    rate: float | None  # °C per hour the start is computed with; None when neither learned nor set
    start_at: datetime.datetime | None  # when an idle floor is switched on; None when none is due
    skipped: str | None  # why the floor got no decision


@dataclasses.dataclass(frozen=True)
class WaterReport:
    """What was decided for the water offset and why."""

    wanted: float | None  # °C; None when skipped
    skipped: str | None


@dataclasses.dataclass(frozen=True)
class RailReport:
    """What was decided for the towel rail and why."""

    wet: bool | None  # None when skipped
    wanted: bool | None  # whether the plug should be on; None when skipped
    skipped: str | None


@dataclasses.dataclass(frozen=True)
class Decision:
    commands: tuple[Command, ...]
    memory: Memory
    report: Mapping[str, RoomReport]  # of the rooms
    floors: Mapping[str, FloorReport] = EMPTY
    water: WaterReport | None = None  # None when the snapshot has no pump
    rail: RailReport | None = None  # None when the snapshot has no rail
