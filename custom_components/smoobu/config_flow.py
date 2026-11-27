"""Config flow for Smoobu."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import SmoobuAuthError, SmoobuClient, SmoobuError
from .const import (
    CONF_API_KEY,
    CONF_API_SECRET,
    CONF_DAYS_FUTURE,
    CONF_DAYS_PAST,
    CONF_DEFAULT_CHECK_IN,
    CONF_DEFAULT_CHECK_OUT,
    CONF_SCAN_INTERVAL,
    CONF_SHOW_BLOCKED,
    CONF_USE_WEBHOOK,
    DEFAULT_CHECK_IN,
    DEFAULT_CHECK_OUT,
    DEFAULT_DAYS_FUTURE,
    DEFAULT_DAYS_PAST,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SHOW_BLOCKED,
    DEFAULT_USE_WEBHOOK,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

PASSWORD = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_API_KEY): PASSWORD,
        vol.Required(CONF_API_SECRET): PASSWORD,
    }
)


async def _validate(hass, api_key: str, api_secret: str) -> dict[str, Any]:
    client = SmoobuClient(async_get_clientsession(hass), api_key, api_secret)
    return await client.get_me()


class SmoobuConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Smoobu."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                me = await _validate(
                    self.hass, user_input[CONF_API_KEY], user_input[CONF_API_SECRET]
                )
            except SmoobuAuthError:
                errors["base"] = "invalid_auth"
            except SmoobuError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error validating Smoobu")
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(str(me.get("id")))
                self._abort_if_unique_id_configured()
                name = " ".join(
                    p for p in (me.get("firstName"), me.get("lastName")) if p
                )
                return self.async_create_entry(
                    title=f"Smoobu {name}".strip() or "Smoobu",
                    data={
                        CONF_API_KEY: user_input[CONF_API_KEY].strip(),
                        CONF_API_SECRET: user_input[CONF_API_SECRET].strip(),
                    },
                )
        return self.async_show_form(
            step_id="user", data_schema=USER_SCHEMA, errors=errors
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await _validate(
                    self.hass, user_input[CONF_API_KEY], user_input[CONF_API_SECRET]
                )
            except SmoobuAuthError:
                errors["base"] = "invalid_auth"
            except SmoobuError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_update_reload_and_abort(
                    self._get_reauth_entry(),
                    data_updates={
                        CONF_API_KEY: user_input[CONF_API_KEY].strip(),
                        CONF_API_SECRET: user_input[CONF_API_SECRET].strip(),
                    },
                )
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=USER_SCHEMA, errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return SmoobuOptionsFlow()


class SmoobuOptionsFlow(OptionsFlow):
    """Options: polling, window, blocked bookings, webhook."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=240, step=1, unit_of_measurement="min",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(
                    CONF_DAYS_PAST, default=DEFAULT_DAYS_PAST
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=730, step=1, mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Required(
                    CONF_DAYS_FUTURE, default=DEFAULT_DAYS_FUTURE
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=7, max=1095, step=1, mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Required(
                    CONF_DEFAULT_CHECK_IN, default=DEFAULT_CHECK_IN
                ): selector.TextSelector(),
                vol.Required(
                    CONF_DEFAULT_CHECK_OUT, default=DEFAULT_CHECK_OUT
                ): selector.TextSelector(),
                vol.Required(
                    CONF_SHOW_BLOCKED, default=DEFAULT_SHOW_BLOCKED
                ): selector.BooleanSelector(),
                vol.Required(
                    CONF_USE_WEBHOOK, default=DEFAULT_USE_WEBHOOK
                ): selector.BooleanSelector(),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                schema, self.config_entry.options
            ),
        )
