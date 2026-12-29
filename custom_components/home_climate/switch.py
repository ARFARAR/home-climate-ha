"""The switch of each rule the user gave none: while it is off, the commands of the rule are only shown."""
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import HomeClimateConfigEntry, Rounds
from .const import SWITCH_NAME, SWITCH_UNIQUE_ID
from .sensor import RoundsEntity


async def async_setup_entry(hass: HomeAssistant, entry: HomeClimateConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    rounds = entry.runtime_data
    async_add_entities([RuleSwitch(rounds, entry.entry_id, rule) for rule in rounds.profile.own_switches])


class RuleSwitch(RoundsEntity, SwitchEntity, RestoreEntity):
    """Lets the commands of one rule be executed; off until the user turns it on, then as it was before a restart."""

    def __init__(self, rounds: Rounds, entry_id: str, rule: str) -> None:
        super().__init__(rounds)
        self._rule = rule
        self._attr_name = SWITCH_NAME.format(rule=rule)
        self._attr_unique_id = SWITCH_UNIQUE_ID.format(entry=entry_id, rule=rule)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        before = await self.async_get_last_state()
        if before is not None and before.state == STATE_ON:
            self._rounds.switch(self._rule, True)

    @property
    def is_on(self) -> bool:
        return self._rounds.switched_on(self._rule)

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._turn(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._turn(False)

    def _turn(self, on: bool) -> None:
        self._rounds.switch(self._rule, on)
        self.async_write_ha_state()
