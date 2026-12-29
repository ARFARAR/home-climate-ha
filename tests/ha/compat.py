"""Loaded before every other pytest plugin (see pytest.ini): lets pytest-homeassistant-custom-component 0.13.375,
made for Home Assistant 2026.10, run on 2026.12. To be removed with the first release of the plugin made for it."""
import homeassistant  # noqa: F401  (replaces httpx, which must happen before a plugin imports httpx)
from homeassistant.components import logger
from homeassistant.components.logger import helpers

# The plugin takes it from where it was in 2026.10.
logger._clear_logger_overwrites = helpers._clear_logger_overwrites
