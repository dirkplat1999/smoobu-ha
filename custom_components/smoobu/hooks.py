"""Optional Smoobu webhook (push) support.

Smoobu pushes newReservation / updateReservation / cancelReservation /
deleteReservation / newMessage / updateRates / onlineCheckInUpdate to an
HTTPS URL. We register a Home Assistant webhook, use the Nabu Casa
cloudhook URL when available (otherwise the external HTTPS URL), and
register that URL with Smoobu via the Webhook Management API.
"""

from __future__ import annotations

import logging
from typing import Any

from aiohttp import web

from homeassistant.components import webhook
from homeassistant.core import HomeAssistant
from homeassistant.helpers.network import NoURLAvailableError

from .api import SmoobuError
from .const import (
    CONF_SMOOBU_WEBHOOK_ID,
    CONF_WEBHOOK_ID,
    DOMAIN,
    EVENT_WEBHOOK,
)
from .coordinator import SmoobuConfigEntry

_LOGGER = logging.getLogger(__name__)

REFRESH_ACTIONS = {
    "newReservation",
    "updateReservation",
    "cancelReservation",
    "deleteReservation",
    "newMessage",
    "onlineCheckInUpdate",
}


async def _get_public_url(hass: HomeAssistant, webhook_id: str) -> str | None:
    """Return a public HTTPS URL for the webhook (cloudhook preferred)."""
    if "cloud" in hass.config.components:
        try:
            from homeassistant.components import cloud  # noqa: PLC0415

            if cloud.async_active_subscription(hass):
                return await cloud.async_get_or_create_cloudhook(hass, webhook_id)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Cloudhook not available: %s", err)
    try:
        url = webhook.async_generate_url(
            hass, webhook_id, allow_internal=False, prefer_external=True
        )
    except NoURLAvailableError:
        return None
    return url if url.startswith("https://") else None


async def async_setup_webhook(hass: HomeAssistant, entry: SmoobuConfigEntry) -> None:
    """Register the local handler and make sure Smoobu knows the URL."""
    coordinator = entry.runtime_data
    webhook_id = entry.data.get(CONF_WEBHOOK_ID)
    if not webhook_id:
        webhook_id = webhook.async_generate_id()
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_WEBHOOK_ID: webhook_id}
        )

    async def _handle(
        hass: HomeAssistant, webhook_id: str, request: web.Request
    ) -> web.Response:
        try:
            payload: dict[str, Any] = await request.json()
        except ValueError:
            return web.Response(status=400)
        action = payload.get("action")
        _LOGGER.debug("Smoobu webhook received: %s", action)
        hass.bus.async_fire(
            EVENT_WEBHOOK,
            {"action": action, "data": payload.get("data"), "entry_id": entry.entry_id},
        )
        if action in REFRESH_ACTIONS:
            await coordinator.async_request_refresh()
        return web.Response(status=200)

    webhook.async_register(
        hass,
        DOMAIN,
        f"Smoobu ({entry.title})",
        webhook_id,
        _handle,
        allowed_methods=["POST"],
        local_only=False,
    )
    entry.async_on_unload(lambda: webhook.async_unregister(hass, webhook_id))

    url = await _get_public_url(hass, webhook_id)
    if not url:
        _LOGGER.warning(
            "Smoobu webhook: no public HTTPS URL (Nabu Casa or external URL) "
            "found, falling back to polling only"
        )
        return

    try:
        existing = await coordinator.client.list_webhooks()
        match = next((w for w in existing if w.get("webhookUrl") == url), None)
        if match is None:
            match = await coordinator.client.create_webhook(url)
            _LOGGER.info("Smoobu webhook registered: %s", match.get("id"))
        if match.get("id") is not None and entry.data.get(
            CONF_SMOOBU_WEBHOOK_ID
        ) != match.get("id"):
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_SMOOBU_WEBHOOK_ID: match["id"]}
            )
    except SmoobuError as err:
        _LOGGER.warning("Could not register Smoobu webhook: %s", err)


async def async_remove_webhook(hass: HomeAssistant, entry: SmoobuConfigEntry) -> None:
    """Remove the webhook at Smoobu and the cloudhook (on entry removal)."""
    smoobu_id = entry.data.get(CONF_SMOOBU_WEBHOOK_ID)
    webhook_id = entry.data.get(CONF_WEBHOOK_ID)
    if smoobu_id is not None:
        from homeassistant.helpers.aiohttp_client import (  # noqa: PLC0415
            async_get_clientsession,
        )

        from .api import SmoobuClient  # noqa: PLC0415

        client = SmoobuClient(
            async_get_clientsession(hass),
            entry.data["api_key"],
            entry.data["api_secret"],
        )
        try:
            await client.delete_webhook(smoobu_id)
        except SmoobuError as err:
            _LOGGER.debug("Could not delete Smoobu webhook: %s", err)
    if webhook_id and "cloud" in hass.config.components:
        try:
            from homeassistant.components import cloud  # noqa: PLC0415

            await cloud.async_delete_cloudhook(hass, webhook_id)
        except Exception:  # noqa: BLE001
            pass
