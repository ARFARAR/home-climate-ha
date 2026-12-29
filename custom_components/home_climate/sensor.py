"""The status of the last round and the degrees the dashboard shows of the rooms."""
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HomeClimateConfigEntry, Rounds
from .const import SHOWN_NAMES, SHOWN_UNIQUE_ID, STATUS_NAME, STATUS_UNIQUE_ID
from .snapshot import room_shown


async def async_setup_entry(hass: HomeAssistant, entry: HomeClimateConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    rounds = entry.runtime_data
    async_add_entities([StatusSensor(rounds), *(
        RoomSensor(rounds, room, value) for room in rounds.profile.shown_rooms for value in ("target", "correction"))])


class RoundsEntity(Entity):
    """Written after every round, never polled. The name is not translated: the entity id is made of it."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, rounds: Rounds) -> None:
        self._rounds = rounds

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._rounds.on_status(self.async_write_ha_state))


class RoomEntity(RoundsEntity):
    """One value of `room_shown`, unknown when the last round did not make it."""

    def __init__(self, rounds: Rounds, room: str, value: str) -> None:
        super().__init__(rounds)
        self._room, self._value = room, value
        self._attr_name = SHOWN_NAMES[value].format(room=room.replace("_", " "))
        self._attr_unique_id = SHOWN_UNIQUE_ID.format(room=room, value=value)

    @property
    def shown(self) -> Any:
        return room_shown(self._rounds.attributes, self._room)[self._value]


class RoomSensor(RoomEntity, SensorEntity):
    """The degrees of a room: its target or the correction of its unit's setpoint."""

    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    @property
    def native_value(self) -> float | None:
        return self.shown


class StatusSensor(RoundsEntity, SensorEntity):
    """The state of the last round, its report in the attributes."""

    _attr_name = STATUS_NAME
    _attr_unique_id = STATUS_UNIQUE_ID

    @property
    def native_value(self) -> str | None:
        return self._rounds.state

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self._rounds.attributes
