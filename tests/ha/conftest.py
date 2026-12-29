"""The invented house of tests/house.py in a real Home Assistant: its entities are bare states, its actions only
recorded, its storage is in memory and its clock stands still until a test moves it."""
import asyncio
import datetime

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import SupportsResponse, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry, async_fire_time_changed, async_mock_restore_state_shutdown_restart)

from custom_components.home_climate.const import DOMAIN  # also shows Home Assistant where the integration is
from tests.house import HOUSE, WEATHER, states

OWN_SWITCHES = "switch.home_climate_"  # what the ids of the integration's switches begin with
STATUS = "sensor.home_climate_status"
START = "2027-01-15T06:30:00+01:00"  # both floors are due, the pump has its night offset, the rail is wet
LATITUDE, LONGITUDE = 52.52, 13.40  # Berlin
TURNS = 50  # of the event loop: nothing here waits for a disk or a network, so a round needs only a few
FORECAST_HOURS = 48


def switch_of(rule):
    return f"{OWN_SWITCHES}{rule}_control"


class Home:
    """Home Assistant with the house, and what a test asks of the integration in it."""

    def __init__(self, hass, freezer):
        self.hass, self._freezer = hass, freezer
        self.calls = []  # (domain, action, data) of everything the integration called, in order
        self.failing = set()  # actions ("notify.phone") and entities whose actions raise
        self.forecasts_asked = 0
        self.outdoor = 5.0  # °C, in every hour of the forecast
        hass.bus.async_listen(EVENT_CALL_SERVICE, self._record)

    @callback  # or it would run in a thread, and the order of the calls would be lost
    def _record(self, event):
        domain, action, data = (event.data[key] for key in ("domain", "service", "service_data"))
        turned_by_the_test = OWN_SWITCHES in str(data.get("entity_id"))
        if domain not in ("weather", DOMAIN) and not turned_by_the_test:
            self.calls.append((domain, action, data))

    def show(self, **changes):
        """The states of the house; `changes` as in tests/house.py."""
        for entity, value in states(**changes).items():
            self.hass.states.async_set(entity, value.state, value.attributes)
        for entity in (entity for entity, value in changes.items() if value is None):
            self.hass.states.async_remove(entity)

    async def fake_actions(self):
        """The actions of the devices of the house: they do nothing."""

        async def act(call):
            if self.failing & {f"{call.domain}.{call.service}", call.data.get("entity_id")}:
                raise RuntimeError("the device does not answer")

        async def forecast(call):
            self.forecasts_asked += 1
            await act(call)
            assert (call.data["entity_id"], call.data["type"]) == (WEATHER, "hourly")
            now = datetime.datetime.now(datetime.UTC).replace(minute=0, second=0, microsecond=0)
            return {WEATHER: {"forecast": [
                {"datetime": (now + datetime.timedelta(hours=hour)).isoformat(), "temperature": self.outdoor,
                 "cloud_coverage": 100} for hour in range(FORECAST_HOURS)]}}

        for domain, action in (("climate", "set_temperature"), ("climate", "turn_on"), ("climate", "turn_off"),
                               ("number", "set_value"), ("notify", "phone")):
            self.hass.services.async_register(domain, action, act)
        self.hass.services.async_register("weather", "get_forecasts", forecast,
                                          supports_response=SupportsResponse.ONLY)

    async def set_up(self, profile=HOUSE):
        """A loaded entry with this profile that has made its first round."""
        entry = MockConfigEntry(domain=DOMAIN, options={} if profile is None else {"profile": profile})
        entry.add_to_hass(self.hass)
        assert await self.hass.config_entries.async_setup(entry.entry_id)
        await self.settle()
        return entry

    async def restart(self, entry, **delta):
        """What a restart of Home Assistant is to the integration: every state is stored and read again. The clock
        moves by `delta` in between."""
        await async_mock_restore_state_shutdown_restart(self.hass)
        assert await self.hass.config_entries.async_unload(entry.entry_id)
        self.calls.clear()
        await self.later(**delta)
        assert await self.hass.config_entries.async_setup(entry.entry_id)
        await self.settle()

    async def settle(self):
        """Waits until the rounds that were asked for are over."""
        for _turn in range(TURNS):
            await asyncio.sleep(0)
            await self.hass.async_block_till_done()

    async def later(self, **delta):
        """Moves the clock and lets everything that was due happen."""
        self._freezer.tick(datetime.timedelta(**delta))
        async_fire_time_changed(self.hass)
        await self.settle()

    async def options(self, entry, profile):
        """Gives the entry another profile through its options."""
        form = await self.hass.config_entries.options.async_init(entry.entry_id)
        result = await self.hass.config_entries.options.async_configure(form["flow_id"], {"profile": profile})
        await self.settle()
        return result

    async def turn(self, rule, on):
        await self.hass.services.async_call(
            "switch", "turn_on" if on else "turn_off", {"entity_id": switch_of(rule)}, blocking=True)
        await self.settle()

    def status(self):
        return self.hass.states.get(STATUS)

    def executed(self):
        """What each command of the last round was for, and whether it was carried out."""
        return {command.get("room") or command.get("floor") or command["rule"]: command["executed"]
                for command in self.status().attributes["commands"]}

    def entities(self):
        """Entity ids of the integration in the registry."""
        return {entity.entity_id for entity in er.async_get(self.hass).entities.values() if entity.platform == DOMAIN}


@pytest.fixture(autouse=True)
def mock_bluetooth_adapters():
    """In place of the plugin's fixture: it patches a function Home Assistant 2026.12 no longer has, and no
    test here needs bluetooth."""


@pytest.fixture
async def home(hass, enable_custom_integrations, hass_storage, freezer):
    """The house at START; an entry a test leaves loaded is unloaded at the end."""
    freezer.move_to(START)
    await hass.config.async_update(latitude=LATITUDE, longitude=LONGITUDE, time_zone="Europe/Berlin")
    assert await async_setup_component(hass, "persistent_notification", {})
    made = Home(hass, freezer)
    await made.fake_actions()
    made.show()
    yield made
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED:
            await hass.config_entries.async_unload(entry.entry_id)
