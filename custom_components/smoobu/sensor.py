"""Sensors for Smoobu."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import SmoobuConfigEntry, SmoobuCoordinator
from .entity import SmoobuEntity

UPCOMING_DAYS = 30
MAX_LIST = 20


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmoobuConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [
        UnreadMessagesSensor(coordinator),
        LatestMessageSensor(coordinator),
        ArrivalsTodaySensor(coordinator),
        DeparturesTodaySensor(coordinator),
        UpcomingBookingsSensor(coordinator),
    ]
    for apt_id in coordinator.data.apartments:
        entities.append(CurrentGuestSensor(coordinator, apt_id))
        entities.append(NextArrivalSensor(coordinator, apt_id))
    async_add_entities(entities)


class _Base(SmoobuEntity, SensorEntity):
    _unrecorded_attributes = frozenset({"bookings", "threads", "booking"})


class UnreadMessagesSensor(_Base):
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:email-alert"

    def __init__(self, coordinator: SmoobuCoordinator) -> None:
        super().__init__(coordinator, "unread_messages")

    @property
    def native_value(self) -> int:
        return self.coordinator.data.unread_messages


class LatestMessageSensor(_Base):
    """Latest message across all conversations; attributes hold recent threads."""

    _attr_icon = "mdi:message-text"

    def __init__(self, coordinator: SmoobuCoordinator) -> None:
        super().__init__(coordinator, "latest_message")

    def _threads(self) -> list[dict[str, Any]]:
        threads = []
        for t in self.coordinator.data.threads:
            b = t.get("booking") or {}
            a = t.get("apartment") or {}
            m = t.get("latest_message") or {}
            threads.append(
                {
                    "reservation_id": b.get("id"),
                    "guest": b.get("guest_name"),
                    "apartment": a.get("name"),
                    "subject": m.get("subject"),
                    "text": (m.get("text_content") or "").strip()[:400],
                    "created_at": m.get("created_at"),
                }
            )
        threads.sort(key=lambda x: x.get("created_at") or "", reverse=True)
        return threads[:MAX_LIST]

    @property
    def native_value(self) -> str | None:
        threads = self._threads()
        if not threads:
            return None
        t = threads[0]
        text = t.get("subject") or t.get("text") or ""
        value = f"{t.get('guest') or '?'}: {text}".replace("\n", " ")
        return value[:250]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        threads = self._threads()
        latest = threads[0] if threads else {}
        return {
            "reservation_id": latest.get("reservation_id"),
            "guest": latest.get("guest"),
            "apartment": latest.get("apartment"),
            "created_at": latest.get("created_at"),
            "text": latest.get("text"),
            "threads": threads,
        }


class _DaySensor(_Base):
    _attr_state_class = SensorStateClass.MEASUREMENT
    _field = "arrival"

    def _items(self):
        today = dt_util.now().date()
        return [
            r
            for r in self.coordinator.reservations_for(None)
            if getattr(r, self._field) == today and not r.is_blocked
        ]

    @property
    def native_value(self) -> int:
        return len(self._items())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"bookings": [r.as_dict() for r in self._items()]}


class ArrivalsTodaySensor(_DaySensor):
    _attr_icon = "mdi:account-arrow-left"
    _field = "arrival"

    def __init__(self, coordinator: SmoobuCoordinator) -> None:
        super().__init__(coordinator, "arrivals_today")


class DeparturesTodaySensor(_DaySensor):
    _attr_icon = "mdi:account-arrow-right"
    _field = "departure"

    def __init__(self, coordinator: SmoobuCoordinator) -> None:
        super().__init__(coordinator, "departures_today")


class UpcomingBookingsSensor(_Base):
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:calendar-clock"

    def __init__(self, coordinator: SmoobuCoordinator) -> None:
        super().__init__(coordinator, "upcoming_bookings")

    def _items(self):
        today = dt_util.now().date()
        until = today + timedelta(days=UPCOMING_DAYS)
        return [
            r
            for r in self.coordinator.reservations_for(None)
            if today <= r.arrival <= until and not r.is_blocked
        ]

    @property
    def native_value(self) -> int:
        return len(self._items())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "days": UPCOMING_DAYS,
            "bookings": [r.as_dict() for r in self._items()[:MAX_LIST]],
        }


class CurrentGuestSensor(_Base):
    _attr_icon = "mdi:account"

    def __init__(self, coordinator: SmoobuCoordinator, apartment_id: int) -> None:
        super().__init__(coordinator, "current_guest", apartment_id)

    @property
    def native_value(self) -> str:
        res = self.coordinator.current_reservation(self.apartment_id)
        return (res.guest_name or "Gast") if res else "Vrij"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        res = self.coordinator.current_reservation(self.apartment_id)
        return res.as_dict() if res else {}


class NextArrivalSensor(_Base):
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:calendar-arrow-right"

    def __init__(self, coordinator: SmoobuCoordinator, apartment_id: int) -> None:
        super().__init__(coordinator, "next_arrival", apartment_id)

    @property
    def native_value(self) -> datetime | None:
        res = self.coordinator.next_reservation(self.apartment_id)
        return res.start if res else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        res = self.coordinator.next_reservation(self.apartment_id)
        return res.as_dict() if res else {}
