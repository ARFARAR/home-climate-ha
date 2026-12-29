"""The rounds in a real Home Assistant: what they show, what they command and when, what survives a restart."""
import datetime
import math

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from tests.house import HOUSE, WEATHER, seen

from .conftest import DOMAIN, switch_of

USERS_SWITCH = "input_boolean.heating"


def setpoint(entity, degrees):
    return ("climate", "set_temperature", {"entity_id": f"climate.{entity}", "temperature": degrees})


# At 06:30, inside the preheat window: the day's setpoint and the boost of 3; the study is not preheated.
ROOM_CALLS = [setpoint("bedroom", 25), setpoint("living_room", 26), setpoint("nursery", 24), setpoint("study", 18)]
BATHROOM_ON = ("climate", "turn_on", {"entity_id": "climate.bathroom_floor"})
FLOOR_CALLS = [BATHROOM_ON, setpoint("bathroom_floor", 31),
               ("climate", "turn_on", {"entity_id": "climate.hall_floor"}), setpoint("hall_floor", 29)]
# From 07:00: the night's offset of 4 is over.
WATER_CALL = ("number", "set_value", {"entity_id": "number.water_offset", "value": 0.0})
# Once the rail has rested, while its sensor still reports.
RAIL_CALL = ("switch", "turn_on", {"entity_id": "switch.towel_rail"})


def rail_only(**more):
    return {"rail": HOUSE["rail"], **more}


async def test_until_a_switch_is_on_the_commands_are_only_shown(home):
    await home.set_up()
    assert home.status().state == "shadow"
    assert home.executed() == dict.fromkeys(
        ("bedroom", "living_room", "nursery", "study", "bathroom_floor", "hall_floor"), False)
    assert home.status().attributes["commands"][0] == {
        "rule": "rooms", "room": "bedroom", "degrees": 25, "executed": False}
    await home.later(minutes=45)
    assert home.executed().keys() >= {"water", "rail"}
    assert home.calls == []


async def test_a_room_shows_its_target_its_call_and_its_correction(hass, home):
    await home.set_up()
    assert hass.states.get("sensor.home_climate_living_room_air_target").state == "26"
    assert hass.states.get("binary_sensor.home_climate_living_room_call").state == "on"
    assert hass.states.get("sensor.home_climate_living_room_correction").state == "0"


async def test_the_switch_of_a_rule_lets_only_its_own_commands_out(home):
    """Each switch by itself, at once and with the exact data."""
    await home.set_up()
    await home.turn("rooms", True)
    assert home.calls == ROOM_CALLS
    assert home.status().state == "ok"
    assert home.executed() == {"bedroom": True, "living_room": True, "nursery": True, "study": True,
                               "bathroom_floor": False, "hall_floor": False}
    await home.turn("rooms", False)
    home.calls.clear()
    await home.turn("floors", True)
    assert home.calls == FLOOR_CALLS
    await home.turn("floors", False)
    assert home.status().state == "shadow"

    await home.later(minutes=45)
    home.calls.clear()
    await home.turn("water", True)
    assert home.calls == [WATER_CALL]
    await home.turn("water", False)
    home.calls.clear()
    await home.turn("rail", True)
    assert home.calls == [RAIL_CALL]


async def test_the_switches_are_off_until_they_are_turned_on_and_a_restart_keeps_them(hass, home):
    entry = await home.set_up()
    assert {hass.states.get(switch_of(rule)).state for rule in ("rooms", "floors", "water", "rail")} == {"off"}
    await home.turn("rooms", True)
    await home.restart(entry)
    assert hass.states.get(switch_of("rooms")).state == "on"
    assert {hass.states.get(switch_of(rule)).state for rule in ("floors", "water", "rail")} == {"off"}
    assert home.calls == ROOM_CALLS  # one round, and it knew the switch
    await home.turn("rooms", False)
    await home.restart(entry)
    assert hass.states.get(switch_of("rooms")).state == "off"
    assert home.calls == []


async def test_a_switch_of_the_user_takes_the_place_of_the_own_one(hass, home):
    await home.set_up({**HOUSE, "switches": {"rooms": USERS_SWITCH}})
    assert switch_of("rooms") not in home.entities()
    for state in ("off", "unavailable", "unknown"):  # and at first there is no such entity
        hass.states.async_set(USERS_SWITCH, state)
        await home.settle()
    assert (home.calls, home.status().state) == ([], "shadow")
    hass.states.async_set(USERS_SWITCH, "on")
    await home.settle()
    assert (home.calls, home.status().state) == (ROOM_CALLS, "ok")


async def test_a_device_that_fails_does_not_keep_the_others_from_their_commands(home):
    await home.set_up()
    home.failing = {"climate.bedroom", "climate.bathroom_floor"}
    await home.turn("rooms", True)
    home.calls.clear()
    await home.turn("floors", True)
    # The setpoint of a floor that was not switched on is not sent.
    assert home.calls == [*ROOM_CALLS, BATHROOM_ON, *FLOOR_CALLS[2:]]
    assert home.executed() == {"bedroom": False, "living_room": True, "nursery": True, "study": True,
                               "bathroom_floor": False, "hall_floor": True}
    assert home.status().state == "ok"


async def test_a_round_is_made_on_the_clock_and_when_a_setting_changes(hass, home):
    entry = await home.set_up()
    rounds = []
    stop = entry.runtime_data.on_status(lambda: rounds.append(None))
    await home.later(minutes=5)
    assert len(rounds) == 1
    hass.states.async_set("input_number.living_day", "24.0")
    await home.settle()
    assert len(rounds) == 2
    hass.states.async_set(WEATHER, "rainy")
    hass.states.async_set("climate.study", "heat", {"temperature": 17, "min_temp": 16, "max_temp": 26})
    await home.settle()
    assert len(rounds) == 2
    stop()


async def test_a_window_that_ends_is_acted_on_at_its_end(home):
    await home.set_up()
    await home.turn("water", True)
    await home.later(minutes=29)
    assert home.calls == []
    await home.later(minutes=1)
    assert home.calls == [WATER_CALL]


@pytest.mark.parametrize(("setting", "shown"), [
    ("input_datetime.day_start", "unavailable"), ("input_number.precool_boost", "unknown"),
    ("input_number.precool_boost", "1.0")])  # above the most this boost may be
async def test_a_missing_setting_of_the_schedule_makes_the_round_incomplete(hass, home, setting, shown):
    await home.set_up()
    await home.turn("rooms", True)
    home.calls.clear()
    hass.states.async_set(setting, shown)
    await home.settle()
    assert home.status().state == "incomplete"
    assert setting in home.status().attributes["reason"]
    assert home.status().attributes["forecast"] == {}
    assert home.calls == []
    assert hass.states.get("sensor.home_climate_living_room_air_target").state == "unknown"
    home.show()
    await home.settle()
    assert home.status().state == "ok"


async def test_floors_water_and_rail_go_on_without_the_schedule_of_the_rooms(hass, home):
    """What is on has to be switched off in time, whatever the rooms lack."""
    await home.set_up()
    await home.turn("water", True)
    hass.states.async_set("input_datetime.day_start", "unavailable")
    await home.later(minutes=30)
    assert home.calls == [WATER_CALL]
    assert home.status().state == "incomplete"


async def test_a_helper_beyond_the_limits_never_reaches_a_floor(hass, home):
    await home.set_up()
    hass.states.async_set("input_number.bathroom_floor", "40.0")
    await home.turn("floors", True)
    assert home.calls == FLOOR_CALLS[2:]
    assert home.status().attributes["floors"]["bathroom_floor"]["skipped"] == "target missing"


async def test_the_memory_survives_a_restart(hass, home, hass_storage):
    """The offset the pump was last seen with is known after the restart, when the pump no longer answers."""
    entry = await home.set_up()
    await home.turn("water", True)
    hass.states.async_set("climate.heat_pump", "unavailable")
    await home.restart(entry, hours=1)
    [shown, pushed] = home.calls
    assert shown[:2] == ("persistent_notification", "create")
    assert shown[2]["notification_id"] == "water_offset_stuck"
    assert "4 °C" in shown[2]["message"]
    assert pushed == ("notify", "phone", {key: shown[2][key] for key in ("title", "message")})
    assert hass_storage[DOMAIN]["data"]["water"]["alerted"] is True

    home.calls.clear()
    await home.later(minutes=5)
    assert home.calls == []  # told once
    hass.states.async_set("climate.heat_pump", "heat")
    await home.later(minutes=5)
    assert ("persistent_notification", "dismiss", {"notification_id": "water_offset_stuck"}) in home.calls


async def test_an_alert_is_not_pushed_unless_the_profile_names_an_action(hass, home):
    await home.set_up({key: value for key, value in HOUSE.items() if key != "notify"})
    await home.turn("water", True)
    hass.states.async_set("climate.heat_pump", "unavailable")
    await home.later(hours=1)
    assert [call[:2] for call in home.calls] == [("persistent_notification", "create")]


async def test_the_journal_is_returned_by_its_action(hass, home, hass_storage):
    async def episodes(**data):
        return await hass.services.async_call(DOMAIN, "episodes", data, blocking=True, return_response=True)

    entry = await home.set_up()
    answer = await episodes()
    assert {episode["subject"] for episode in answer["open"]} == {"bedroom", "living_room", "nursery"}
    assert answer["finished"] == []

    hass.states.async_set("climate.nursery", "off", hass.states.get("climate.nursery").attributes)
    await home.later(minutes=5)
    [finished] = (await episodes())["finished"]
    assert (finished["subject"], finished["ended"]) == ("nursery", "2027-01-15T06:35:00")
    assert home.status().attributes["episodes_finished"] == 1
    assert (await episodes(since="2027-01-15T06:35:00"))["finished"] == [finished]
    assert (await episodes(since="2027-01-15T05:35:01+00:00"))["finished"] == []  # 06:35:01 in Berlin
    with pytest.raises(ServiceValidationError, match="soon"):
        await episodes(since="soon")

    await home.restart(entry)
    assert (await episodes())["finished"] == [finished]
    await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(ServiceValidationError):
        await episodes()


async def test_a_journal_that_cannot_be_read_is_left_alone_and_stops_nothing(hass, home, hass_storage):
    broken = {"version": 1, "minor_version": 1, "key": f"{DOMAIN}_episodes", "data": {"open": 5}}
    hass_storage[f"{DOMAIN}_episodes"] = broken
    await home.set_up()
    await home.turn("rooms", True)
    assert home.calls == ROOM_CALLS
    assert hass_storage[f"{DOMAIN}_episodes"]["data"] == {"open": 5}
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(DOMAIN, "episodes", {}, blocking=True, return_response=True)


async def test_the_forecast_is_fetched_and_every_room_with_a_model_gets_a_plan(home):
    await home.later(hours=16, minutes=30)  # 23:00
    home.show()
    await home.set_up()
    await home.later(minutes=5)
    assert home.forecasts_asked == 1
    shown = home.status().attributes["forecast"]
    assert set(shown) == {"bedroom", "living_room"}
    hall = shown["living_room"]
    assert (hall["skipped"], hall["target"], hall["ready_at"]) == (None, 23, "2027-01-16T07:00:00+01:00")
    # 23.71 °C cools towards 5 °C for 7 h 55 min; the night's setpoint of 18 is not reached.
    assert abs(hall["free"] - (5.0 + 18.71 * math.exp(-0.0125 * (7 + 55 / 60)))) < 0.05
    start = datetime.datetime.fromisoformat(hall["start"])
    assert datetime.datetime.fromisoformat("2027-01-16T00:00:00+01:00") < start
    assert start < datetime.datetime.fromisoformat("2027-01-16T07:00:00+01:00")
    await home.later(hours=1)
    assert home.forecasts_asked == 2


async def test_a_plan_starts_the_preheat_before_the_start_of_the_schedule(home):
    """03:00, -10 °C, 19 °C in the living room: at 0.8 °C an hour it must heat now to have 23 °C at 07:00."""
    cold = {"sensor.living_room_air": seen("19.0")}
    await home.later(hours=20, minutes=25)  # 02:55
    home.outdoor = -10.0
    home.show(**cold)
    await home.set_up()
    assert home.status().attributes["rooms"]["living_room"]["target"] == 18  # nothing is fetched yet
    await home.later(minutes=5)
    assert home.status().attributes["rooms"]["living_room"]["target"] == 23  # without the boost of the schedule


async def test_a_forecast_that_fails_is_asked_again_and_stops_nothing(home):
    home.failing = {"weather.get_forecasts"}
    await home.set_up()
    await home.turn("rooms", True)
    assert home.calls == ROOM_CALLS
    assert home.status().attributes["forecast"]["living_room"]["skipped"] == "no forecast"
    assert home.forecasts_asked == 1
    home.failing.clear()
    await home.later(minutes=5)
    assert home.forecasts_asked == 2
    await home.later(minutes=5)
    assert home.status().attributes["forecast"]["living_room"]["skipped"] is None


async def test_without_a_model_no_forecast_is_asked_for_and_no_trace_is_kept(home, hass_storage):
    entry = await home.set_up(rail_only(weather=HOUSE["weather"]))
    await home.later(hours=2)
    assert home.forecasts_asked == 0
    assert home.status().attributes["forecast"] == {}
    await home.hass.config_entries.async_unload(entry.entry_id)
    assert f"{DOMAIN}_forecast" not in hass_storage


async def test_the_trace_is_written_when_the_entry_is_unloaded_and_read_again(home, hass_storage):
    entry = await home.set_up()
    await home.later(minutes=5)
    assert entry.runtime_data.forecasts.trace_counts() == {"bedroom": 2, "living_room": 2}
    await home.restart(entry, minutes=5)
    assert len(hass_storage[f"{DOMAIN}_forecast"]["data"]["living_room"]) == 2
    assert entry.runtime_data.forecasts.trace_counts() == {"bedroom": 3, "living_room": 3}


async def test_a_rule_that_is_all_there_is_runs_alone(hass, home):
    await home.set_up(rail_only())
    assert home.status().state == "shadow"
    await home.later(minutes=45)
    await home.turn("rail", True)
    assert home.calls == [RAIL_CALL]
    assert home.entities() == {"sensor.home_climate_status", switch_of("rail")}
