"""Smoobu integration for Home Assistant.

Shows Smoobu bookings as calendars and sensors, exposes guest
communication (threads, messages) and lets you send messages.
"""

from __future__ import annotations

import logging

import voluptuous as vol

from homeassistant.const import Platform
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import SmoobuClient, SmoobuError
from .const import (
    ATTR_CONFIG_ENTRY_ID,
    ATTR_INTERNAL,
    ATTR_MESSAGE,
    ATTR_ONLY_GUEST,
    ATTR_RECIPIENT,
    ATTR_RESERVATION_ID,
    ATTR_SUBJECT,
    CONF_API_KEY,
    CONF_API_SECRET,
    CONF_USE_WEBHOOK,
    DEFAULT_USE_WEBHOOK,
    DOMAIN,
    MESSAGE_TYPE_INBOX,
    MESSAGE_TYPE_OUTBOX,
    SERVICE_GET_MESSAGES,
    SERVICE_REFRESH,
    SERVICE_SEND_MESSAGE,
)
from .coordinator import SmoobuConfigEntry, SmoobuCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.CALENDAR,
    Platform.SENSOR,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

SEND_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Required(ATTR_RESERVATION_ID): vol.Coerce(int),
        vol.Required(ATTR_MESSAGE): cv.string,
        vol.Optional(ATTR_SUBJECT): cv.string,
        vol.Optional(ATTR_RECIPIENT, default="guest"): vol.In(["guest", "host"]),
        vol.Optional(ATTR_INTERNAL, default=False): cv.boolean,
    }
)
GET_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Required(ATTR_RESERVATION_ID): vol.Coerce(int),
        vol.Optional(ATTR_ONLY_GUEST, default=True): cv.boolean,
    }
)
REFRESH_SCHEMA = vol.Schema({vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string})


def _get_coordinator(hass: HomeAssistant, call: ServiceCall) -> SmoobuCoordinator:
    entries = [
        e
        for e in hass.config_entries.async_loaded_entries(DOMAIN)
        if getattr(e, "runtime_data", None) is not None
    ]
    entry_id = call.data.get(ATTR_CONFIG_ENTRY_ID)
    if entry_id:
        entries = [e for e in entries if e.entry_id == entry_id]
    if not entries:
        raise ServiceValidationError("Geen actieve Smoobu-integratie gevonden")
    if len(entries) > 1 and not entry_id:
        raise ServiceValidationError(
            "Meerdere Smoobu-accounts: geef config_entry_id op"
        )
    return entries[0].runtime_data


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register services once."""

    async def _send(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call)
        rid = call.data[ATTR_RESERVATION_ID]
        try:
            if call.data[ATTR_RECIPIENT] == "host":
                await coordinator.client.send_message_to_host(
                    rid,
                    call.data[ATTR_MESSAGE],
                    call.data.get(ATTR_SUBJECT),
                    call.data[ATTR_INTERNAL],
                )
            else:
                await coordinator.client.send_message_to_guest(
                    rid, call.data[ATTR_MESSAGE], call.data.get(ATTR_SUBJECT)
                )
        except SmoobuError as err:
            raise HomeAssistantError(f"Bericht versturen mislukt: {err}") from err
        await coordinator.async_request_refresh()

    async def _get(call: ServiceCall) -> ServiceResponse:
        coordinator = _get_coordinator(hass, call)
        rid = call.data[ATTR_RESERVATION_ID]
        try:
            messages = await coordinator.client.get_messages(
                rid, call.data[ATTR_ONLY_GUEST]
            )
        except SmoobuError as err:
            raise HomeAssistantError(f"Berichten ophalen mislukt: {err}") from err
        out = []
        for msg in messages:
            mtype = msg.get("type")
            out.append(
                {
                    "id": msg.get("id"),
                    "subject": msg.get("subject"),
                    "message": msg.get("message"),
                    "direction": "in"
                    if mtype == MESSAGE_TYPE_INBOX
                    else "out"
                    if mtype == MESSAGE_TYPE_OUTBOX
                    else mtype,
                }
            )
        return {"reservation_id": rid, "count": len(out), "messages": out}

    async def _refresh(call: ServiceCall) -> None:
        await _get_coordinator(hass, call).async_refresh()

    hass.services.async_register(DOMAIN, SERVICE_SEND_MESSAGE, _send, SEND_SCHEMA)
    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_MESSAGES,
        _get,
        GET_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(DOMAIN, SERVICE_REFRESH, _refresh, REFRESH_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SmoobuConfigEntry) -> bool:
    """Set up Smoobu from a config entry."""
    client = SmoobuClient(
        async_get_clientsession(hass),
        entry.data[CONF_API_KEY],
        entry.data[CONF_API_SECRET],
    )
    coordinator = SmoobuCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    # Account device first, so apartment devices can reference it (via_device)
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="Smoobu",
        model="Account",
        entry_type=dr.DeviceEntryType.SERVICE,
        configuration_url="https://login.smoobu.com",
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Webhook setup may store ids in entry.data; do it before the update
    # listener is attached so that does not trigger a reload loop.
    if entry.options.get(CONF_USE_WEBHOOK, DEFAULT_USE_WEBHOOK):
        from .hooks import async_setup_webhook  # noqa: PLC0415

        await async_setup_webhook(hass, entry)

    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: SmoobuConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: SmoobuConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: SmoobuConfigEntry) -> None:
    """Clean up the Smoobu webhook when the integration is removed."""
    from .hooks import async_remove_webhook  # noqa: PLC0415

    await async_remove_webhook(hass, entry)
