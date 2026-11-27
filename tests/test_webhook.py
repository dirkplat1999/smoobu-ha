import custom_components.smoobu.api  # noqa
from unittest.mock import patch
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from tests.test_smoobu import BOOKINGS, THREADS, P

async def test_webhook(hass: HomeAssistant, hass_client_no_auth):
    await async_setup_component(hass, "http", {})
    hass.config.external_url = "https://example.ui.nabu.casa"
    created = []
    async def create(self, url): created.append(url); return {"id": 55, "webhookUrl": url}
    entry = MockConfigEntry(domain="smoobu", title="Smoobu", data={"api_key": "k", "api_secret": "s"}, options={"use_webhook": True}, unique_id="7")
    entry.add_to_hass(hass)
    with patch(P+"get_apartments", return_value=[{"id": 10, "name": "Huisje 10"}]), \
         patch(P+"get_reservations", return_value=BOOKINGS) as gr, patch(P+"get_threads", return_value=THREADS), \
         patch(P+"list_webhooks", return_value=[]), patch(P+"create_webhook", create):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        print("registered", created, entry.data)
        events = []
        hass.bus.async_listen("smoobu_webhook", lambda e: events.append(e.data["action"]))
        client = await hass_client_no_auth()
        n = gr.call_count
        resp = await client.post(f"/api/webhook/{entry.data['webhook_id']}", json={"action": "newReservation", "user": 1, "data": {"id": 9}})
        await hass.async_block_till_done()
        print("status", resp.status, events, "refetched", gr.call_count > n)
        assert resp.status == 200 and created
