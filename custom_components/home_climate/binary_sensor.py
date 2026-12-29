"""Whether each room of the dashboard calls for its unit."""
from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HomeClimateConfigEntry
from .sensor import RoomEntity


async def async_setup_entry(hass: HomeAssistant, entry: HomeClimateConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    rounds = entry.runtime_data
    async_add_entities([CallSensor(rounds, room, "call") for room in rounds.profile.shown_rooms])


class CallSensor(RoomEntity, BinarySensorEntity):
    """The call of a room."""

    @property
    def is_on(self) -> bool | None:
        return self.shown
