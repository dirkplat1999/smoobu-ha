import custom_components.smoobu.api  # noqa
import datetime as d
from unittest.mock import patch
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

today = dt_util.now().date()
def bk(i, apt, arr, dep, name, **kw):
    b = {"id": i, "reference-id": f"R{i}", "type": "reservation", "arrival": str(arr), "departure": str(dep),
         "apartment": {"id": apt, "name": f"Huisje {apt}"}, "channel": {"id": 1, "name": "Airbnb"},
         "guest-name": name, "email": "g@x.nl", "phone": "+316", "adults": 2, "children": 1,
         "check-in": "00:01", "check-out": "23:59", "notice": "", "price": 250, "price-paid": "Yes", "is-blocked-booking": False}
    b.update(kw); return b
BOOKINGS = [bk(1, 10, today - d.timedelta(days=1), today + d.timedelta(days=2), "Jan Jansen"),
            bk(2, 11, today, today + d.timedelta(days=3), "Piet"),
            bk(3, 10, today + d.timedelta(days=5), today + d.timedelta(days=7), "Klaas"),
            bk(5, 10, today + d.timedelta(days=8), today + d.timedelta(days=9), "Weg", type="cancellation"),
            bk(4, 11, today + d.timedelta(days=10), today + d.timedelta(days=12), "", **{"is-blocked-booking": True})]
THREADS = {"unread_messages": 3, "threads": [{"booking": {"id": 1, "guest_name": "Jan Jansen"}, "apartment": {"id": 10, "name": "Huisje 10"},
           "latest_message": {"id": 99, "subject": "Vraag", "text_content": "Hoe laat kunnen we inchecken?", "created_at": "2026-11-27 08:00:00"}}]}
P = "custom_components.smoobu.api.SmoobuClient."

async def test_all(hass: HomeAssistant):
    sent = []
    async def send(self, rid, msg, subj=None): sent.append((rid, msg, subj)); return {}
    async def msgs(self, rid, only_guest=True): return [{"id": 1, "subject": "a", "message": "hoi", "type": 1}, {"id": 2, "subject": "b", "message": "welkom", "type": 2}]
    with patch(P+"get_me", return_value={"id": 7, "firstName": "Dirk", "lastName": "Plat"}), \
         patch(P+"get_apartments", return_value=[{"id": 10, "name": "Huisje 10"}, {"id": 11, "name": "Huisje 11"}]), \
         patch(P+"get_reservations", return_value=BOOKINGS), patch(P+"get_threads", return_value=THREADS), \
         patch(P+"send_message_to_guest", send), patch(P+"get_messages", msgs):
        r = await hass.config_entries.flow.async_init("smoobu", context={"source": "user"})
        assert r["type"] == "form"
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"api_key": "k", "api_secret": "s"})
        print("flow:", r["type"], r.get("title"))
        await hass.async_block_till_done()
        entry = hass.config_entries.async_entries("smoobu")[0]
        print("state", entry.state)
        for s in sorted(hass.states.async_all(), key=lambda s: s.entity_id):
            print(s.entity_id, "=", s.state, {k: v for k, v in s.attributes.items() if k in ("message","start_time","guest","reservation_id","friendly_name")})
        cal = [s.entity_id for s in hass.states.async_all("calendar")]
        allcal = [c for c in cal if "alle" in c or "all" in c][0]
        ev = await hass.services.async_call("calendar", "get_events", {"entity_id": allcal, "duration": {"days": 30}}, blocking=True, return_response=True)
        for e in ev[allcal]["events"]: print("  EV", e["start"], e["end"], e["summary"]); 
        print(ev[allcal]["events"][0]["description"])
        # browse far future -> triggers fetch_range
        ev2 = await hass.services.async_call("calendar", "get_events", {"entity_id": allcal, "start_date_time": "2028-01-01 00:00:00", "end_date_time": "2028-02-01 00:00:00"}, blocking=True, return_response=True)
        print("far future events", len(ev2[allcal]["events"]))
        await hass.services.async_call("smoobu", "send_message", {"reservation_id": 1, "message": "Welkom!"}, blocking=True)
        assert sent == [(1, "Welkom!", None)]
        resp = await hass.services.async_call("smoobu", "get_messages", {"reservation_id": 1}, blocking=True, return_response=True)
        print("msgs", resp)
        events = []
        hass.bus.async_listen("smoobu_new_message", lambda e: events.append(e.data))
        THREADS["threads"][0]["latest_message"] = {"id": 100, "subject": "Nog een vraag", "text_content": "Parkeren?", "created_at": "2026-11-27 09:00:00"}
        await hass.services.async_call("smoobu", "refresh", {}, blocking=True)
        await hass.async_block_till_done()
        print("new message events", events)
        r = await hass.config_entries.options.async_init(entry.entry_id)
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"scan_interval": 5, "days_past": 10, "days_future": 200, "default_check_in": "16:00", "default_check_out": "10:00", "show_blocked": False, "use_webhook": False})
        await hass.async_block_till_done()
        print("options", r["type"], entry.state)
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_movements(hass: HomeAssistant):
    with patch(P+"get_me", return_value={"id": 7, "firstName": "Dirk", "lastName": "Plat"}), \
         patch(P+"get_apartments", return_value=[{"id": 10, "name": "Huisje 10"}, {"id": 11, "name": "Huisje 11"}]), \
         patch(P+"get_reservations", return_value=BOOKINGS), patch(P+"get_threads", return_value=THREADS):
        entry = MockConfigEntry(domain="smoobu", title="Smoobu", data={"api_key": "k", "api_secret": "s"}, unique_id="7")
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        ids = [s.entity_id for s in hass.states.async_all("calendar")]
        print(ids)
        mv = [i for i in ids if "arrivals" in i or "aankomst" in i or "movements" in i]
        assert mv
        ev = await hass.services.async_call("calendar", "get_events", {"entity_id": mv[0], "duration": {"days": 14}}, blocking=True, return_response=True)
        for e in ev[mv[0]]["events"]: print(e["start"], e["end"], e["summary"])
        print(hass.states.get(mv[0]).attributes.get("message"))
