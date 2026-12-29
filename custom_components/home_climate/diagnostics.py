"""What a user can attach to a report: the profile, the last round, how much of a trace the forecast has and what came
of the lessons. The place of the house is in none of them; the ids of its entities are, they tell the profile."""
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from . import HomeClimateConfigEntry
from .learned import lessons_told


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: HomeClimateConfigEntry) -> dict[str, Any]:
    told: dict[str, Any] = {"options": dict(entry.options)}
    if entry.state is not ConfigEntryState.LOADED:  # a profile that no longer parses is worth a report too
        return {**told, "not_loaded": entry.reason}
    rounds = entry.runtime_data
    return {**told, "status": {"state": rounds.state, "attributes": rounds.attributes},
            "trace_points": rounds.forecasts.trace_counts(), "learning": lessons_told(rounds.learning.knowledge)}
