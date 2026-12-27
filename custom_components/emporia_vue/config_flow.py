from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import aiohttp_client

from .api import EmporiaAuthError, EmporiaClient, EmporiaError, EmporiaTokenError
from .const import CONF_API_TOKEN, DEFAULT_WS_URL, DOMAIN

_LOGGER = logging.getLogger(__name__)

USER_SCHEMA = vol.Schema(
    {
        vol.Required("ws_url", default=DEFAULT_WS_URL): str,
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): str,
        vol.Optional(CONF_API_TOKEN): str,
    }
)
REAUTH_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_PASSWORD): str,
        vol.Optional(CONF_API_TOKEN): str,
    }
)


class EmporiaVueConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Emporia Vue WS add-on."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            ws_url = user_input["ws_url"]
            await self.async_set_unique_id(f"{DOMAIN}_{ws_url}")
            self._abort_if_unique_id_configured()

            if error := await self._async_test(user_input):
                errors["base"] = error
            else:
                return self.async_create_entry(
                    title=f"Emporia Vue ({ws_url})", data=user_input
                )

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> FlowResult:
        """Handle credentials that Emporia rejects, or a token that the app rejects."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Ask for the new password and API token."""
        errors: dict[str, str] = {}
        entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
        assert entry is not None

        if user_input is not None:
            # A token that was cleared in the form is missing from the input.
            data = {k: v for k, v in entry.data.items() if k != CONF_API_TOKEN}
            data.update(user_input)
            if error := await self._async_test(data):
                errors["base"] = error
            else:
                self.hass.config_entries.async_update_entry(entry, data=data)
                await self.hass.config_entries.async_reload(entry.entry_id)
                return self.async_abort(reason="reauth_successful")

        suggested = user_input or {CONF_API_TOKEN: entry.data.get(CONF_API_TOKEN)}
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(REAUTH_SCHEMA, suggested),
            description_placeholders={"username": entry.data[CONF_USERNAME]},
            errors=errors,
        )

    async def _async_test(self, data: Mapping[str, Any]) -> str | None:
        """Return the error of a connection with these settings, or None."""
        client = EmporiaClient(
            session=aiohttp_client.async_get_clientsession(self.hass),
            ws_url=data["ws_url"],
            username=data[CONF_USERNAME],
            password=data[CONF_PASSWORD],
            api_token=data.get(CONF_API_TOKEN),
        )
        try:
            await client.async_connect()
        except EmporiaTokenError:
            return "invalid_api_token"
        except EmporiaAuthError:
            return "invalid_auth"
        except EmporiaError as err:
            _LOGGER.debug("Cannot connect to %s: %s", data["ws_url"], err)
            return "cannot_connect"
        finally:
            await client.async_close()
        return None
