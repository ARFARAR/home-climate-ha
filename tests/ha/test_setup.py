"""Setup, options, entities and diagnostics of the integration in a real Home Assistant."""
import json

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events
from pytest_homeassistant_custom_component.components.diagnostics import get_diagnostics_for_config_entry

from tests.house import HOUSE, with_value

from .conftest import DOMAIN, LATITUDE, LONGITUDE, STATUS, switch_of

BAD_PROFILE = with_value(HOUSE, "rooms.study.heat_day", 60)
RULES = ("rooms", "floors", "water", "rail")


def shown_of(room):
    return {f"sensor.home_climate_{room}_air_target", f"sensor.home_climate_{room}_correction",
            f"binary_sensor.home_climate_{room}_call"}


def without_nursery():
    return {**HOUSE, "rooms": {name: room for name, room in HOUSE["rooms"].items() if name != "nursery"}}


async def test_the_flow_asks_once_and_adds_the_entry(hass, home):
    asked = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert (asked["type"], asked["step_id"]) == (FlowResultType.FORM, "user")
    added = await hass.config_entries.flow.async_configure(asked["flow_id"], {})
    await home.settle()
    assert added["type"] is FlowResultType.CREATE_ENTRY
    assert added["result"].state is ConfigEntryState.LOADED
    second = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert second["type"] is FlowResultType.ABORT


async def test_without_a_profile_the_status_says_so_and_nothing_runs(home):
    for profile in (None, {}, {"mode": "heating", "weather": HOUSE["weather"]}):
        entry = await home.set_up(profile)
        assert home.entities() == {STATUS}
        await home.later(minutes=10)
        assert home.status().state == "not_configured"
        assert "options" in home.status().attributes["reason"]
        assert (home.calls, home.forecasts_asked) == ([], 0)
        assert await home.hass.config_entries.async_remove(entry.entry_id)


async def test_the_options_refuse_a_bad_profile_and_take_a_good_one(hass, home):
    entry = await home.set_up(None)
    form = await hass.config_entries.options.async_init(entry.entry_id)
    assert (form["type"], form["step_id"]) == (FlowResultType.FORM, "init")

    refused = await hass.config_entries.options.async_configure(form["flow_id"], {"profile": BAD_PROFILE})
    assert (refused["type"], refused["errors"]) == (FlowResultType.FORM, {"profile": "bad_profile"})
    assert "rooms.study.heat_day" in refused["description_placeholders"]["error"]
    typed = {str(key): key.description["suggested_value"] for key in refused["data_schema"].schema}
    assert typed == {"profile": BAD_PROFILE}
    assert dict(entry.options) == {}
    assert home.status().state == "not_configured"

    taken = await hass.config_entries.options.async_configure(form["flow_id"], {"profile": HOUSE})
    await home.settle()
    assert taken["type"] is FlowResultType.CREATE_ENTRY
    assert dict(entry.options) == {"profile": HOUSE}
    assert home.status().state == "shadow"  # loaded again with the new options


async def test_the_options_show_the_profile_in_use(hass, home):
    entry = await home.set_up()
    form = await hass.config_entries.options.async_init(entry.entry_id)
    [field] = form["data_schema"].schema
    assert field.description["suggested_value"] == HOUSE


async def test_a_stored_profile_that_no_longer_parses_stops_the_setup_and_forgets_nothing(hass, home):
    entry = await home.set_up()
    known = home.entities()
    await hass.config_entries.async_unload(entry.entry_id)
    hass.config_entries.async_update_entry(entry, options={"profile": BAD_PROFILE})
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert "rooms.study.heat_day" in entry.reason
    assert home.entities() == known


async def test_a_system_in_fahrenheit_stops_the_setup(hass, home):
    hass.config.units = US_CUSTOMARY_SYSTEM
    entry = MockConfigEntry(domain=DOMAIN, options={"profile": HOUSE})
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert "°F" in entry.reason
    assert (home.status(), home.calls) == (None, [])


async def test_a_system_changed_to_fahrenheit_later_decides_nothing(hass, home):
    await home.set_up()
    await home.turn("rooms", True)
    home.calls.clear()
    hass.config.units = US_CUSTOMARY_SYSTEM
    await home.later(minutes=5)
    assert home.status().state == "incomplete"
    assert "°C" in home.status().attributes["reason"]
    assert home.calls == []
    hass.config.units = METRIC_SYSTEM
    await home.later(minutes=5)
    assert home.status().state == "ok"


async def test_the_entities_are_those_of_the_profile(home):
    await home.set_up()
    assert home.entities() == {STATUS, *map(switch_of, RULES),  # the study has no air sensor
                               *shown_of("bedroom"), *shown_of("living_room"), *shown_of("nursery")}


async def test_what_leaves_the_profile_leaves_home_assistant(hass, home):
    entry = await home.set_up()
    before = home.entities()
    changes = async_capture_events(hass, er.EVENT_ENTITY_REGISTRY_UPDATED)
    await home.options(entry, {**without_nursery(), "switches": {"floors": "input_boolean.floors"}})
    gone = {*shown_of("nursery"), switch_of("floors")}
    assert {change.data["entity_id"] for change in changes if change.data["action"] == "remove"} == gone
    assert home.entities() == before - gone
    assert {entity for entity in before if hass.states.get(entity) is not None} == before - gone


async def test_an_entity_the_user_renamed_keeps_its_name_when_the_profile_changes(hass, home):
    entry = await home.set_up()
    er.async_get(hass).async_update_entity(switch_of("rail"), new_entity_id="switch.my_rail")
    await home.settle()
    await home.options(entry, without_nursery())
    assert "switch.my_rail" in home.entities()
    assert switch_of("rail") not in home.entities()


async def test_an_integration_added_again_starts_with_its_switches_off(hass, home):
    """Home Assistant gives an entity it once knew its old state back; whoever starts anew has turned nothing on."""
    entry = await home.set_up()
    await home.turn("rooms", True)
    assert await hass.config_entries.async_remove(entry.entry_id)
    await home.settle()
    home.calls.clear()
    await home.set_up()
    assert hass.states.get(switch_of("rooms")).state == "off"
    assert (home.status().state, home.calls) == ("shadow", [])


async def test_the_diagnostics_tell_the_profile_and_the_last_round_but_not_the_place(
        hass, home, hass_client, socket_enabled):
    entry = await home.set_up()
    told = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert told["options"] == {"profile": HOUSE}
    assert told["status"]["state"] == "shadow"
    assert told["status"]["attributes"]["rooms"]["study"]["target"] == 18
    assert told["trace_points"] == {"bedroom": 1, "living_room": 1}
    text = json.dumps(told)
    assert str(LATITUDE) not in text and str(LONGITUDE) not in text


async def test_the_diagnostics_of_an_entry_that_did_not_load_tell_why(hass, home, hass_client, socket_enabled):
    entry = MockConfigEntry(domain=DOMAIN, options={"profile": BAD_PROFILE})
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    told = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert told["options"] == {"profile": BAD_PROFILE}
    assert "rooms.study.heat_day" in told["not_loaded"]
