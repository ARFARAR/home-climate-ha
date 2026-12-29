"""Constants of the shell."""
import types

DOMAIN = "home_climate"
ENTRY_TITLE = "Home Climate"  # the name of the one entry in the UI
CONF_PROFILE = "profile"  # the option that describes the house

ROUND_SECONDS = 300  # a room and a floor move by a few hundredths of a degree in a minute: more often is no use
STORAGE_KEY = DOMAIN  # the file of the core's memory in Home Assistant's storage folder
STORAGE_VERSION = 1  # raised when the stored form of the memory changes; then a migration is due
EPISODES_KEY = f"{DOMAIN}_episodes"  # the file of the journal: open and finished episodes
EPISODES_VERSION = 1  # raised when the stored form of the episodes changes; then a migration is due
FORECAST_KEY = f"{DOMAIN}_forecast"  # the file of the rooms' recorded trace
FORECAST_VERSION = 1  # raised when the stored form of the trace changes; then a migration is due
TRACE_SAVE_SECONDS = 900  # between two writes of the trace: an SD card is spared one every round
LEARNED_KEY = f"{DOMAIN}_learned"  # the file of what the rooms recorded and learned
LEARNED_VERSION = 1  # raised when its stored form changes; then a migration is due
LEARNED_SAVE_SECONDS = 3600  # between two writes of it: it holds weeks, and an hour more or less teaches nothing
FETCH_SECONDS = 3600  # between two fetches of the hourly forecast: it has a value an hour
FETCH_RETRY_SECONDS = ROUND_SECONDS  # after a failed one: at a start the weather may come up after this integration
FORECAST_MAX_AGE_HOURS = 6.0  # an older answer counts as none: the weather models are run anew every few hours
BACKTEST_HORIZONS = (1.0, 3.0, 6.0)  # hours: a short preheat, a long one, most of a night
TRACE_HOURS = 48.0  # the recorded trace the models are checked on: two nights and two days

SERVICE_EPISODES = "episodes"  # returns the journal
ATTR_SINCE = "since"  # its field: only episodes finished at or after this time

STATE_OK = "ok"
STATE_SHADOW = "shadow"  # no rule is switched on: commands are only shown
STATE_INCOMPLETE = "incomplete"  # no room was decided, or nothing at all; the reason is in the attributes
STATE_NOT_CONFIGURED = "not_configured"  # no profile, or one without a rule: there are no rounds
NOT_CONFIGURED_REASON = "No room, floor, heat pump or towel rail is described yet: open the options of Home Climate"
CALL_SECONDS = 30  # a service call that takes longer is given up: the other devices wait for it
MINUTES_AN_HOUR = 60
SECONDS_A_MINUTE = 60

# There is one entry, so the unique id of what only shows need not name it. Entity ids are made of the names.
STATUS_NAME = "Home Climate status"  # `sensor.home_climate_status`
STATUS_UNIQUE_ID = "status"
SHOWN_NAMES = types.MappingProxyType({  # what is shown of a room regulated by its air -> the name of its entity
    "target": "Home Climate {room} air target",
    "call": "Home Climate {room} call",
    "correction": "Home Climate {room} correction",
})
SHOWN_UNIQUE_ID = "{room}_{value}"  # `value` is a key of `SHOWN_NAMES`
SWITCH_NAME = "Home Climate {rule} control"
SWITCH_UNIQUE_ID = "{entry}_{rule}_control"  # names the entry: one added anew must not get an old "on" back
