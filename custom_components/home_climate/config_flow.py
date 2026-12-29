"""Setup from the UI: one confirmation, nothing to fill in. Options: the profile of the house."""
from typing import Any

import probatio

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.core import callback
from homeassistant.helpers.selector import ObjectSelector

from .const import CONF_PROFILE, DOMAIN, ENTRY_TITLE
from .profile import ProfileError, parse_profile

OPTIONS_SCHEMA = probatio.Schema({probatio.Optional(CONF_PROFILE): ObjectSelector()})


class HomeClimateConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> "HomeClimateOptionsFlow":
        return HomeClimateOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title=ENTRY_TITLE, data={})
        return self.async_show_form(step_id="user")


class HomeClimateOptionsFlow(OptionsFlowWithReload):
    """One form; a profile that does not parse is shown again as it was typed, with what is wrong in it."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors, problem = {}, ""
        if user_input is not None:
            try:
                parse_profile(user_input.get(CONF_PROFILE))
            except ProfileError as error:
                errors, problem = {CONF_PROFILE: "bad_profile"}, str(error)
            else:
                return self.async_create_entry(data=user_input)
        shown = self.config_entry.options if user_input is None else user_input
        return self.async_show_form(
            step_id="init", data_schema=self.add_suggested_values_to_schema(OPTIONS_SCHEMA, shown),
            errors=errors, description_placeholders={"error": problem})
