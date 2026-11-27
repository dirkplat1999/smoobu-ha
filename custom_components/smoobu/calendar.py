"""Calendar entities: one per apartment plus one with all bookings."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api import SmoobuError
from .coordinator import Reservation, SmoobuConfigEntry, SmoobuCoordinator
from .entity import SmoobuEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmoobuConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities: list[CalendarEntity] = [SmoobuCalendar(coordinator, None)]
    for apt_id in coordinator.data.apartments:
        entities.append(SmoobuCalendar(coordinator, apt_id))
        entities.append(SmoobuMovementsCalendar(coordinator, apt_id))
    async_add_entities(entities)


def _movement_events(res: Reservation) -> list[CalendarEvent]:
    """All-day events on the arrival and on the departure day."""
    if res.is_blocked:
        return []
    persons = res.adults + res.children
    nights = f"{res.nights} {'nacht' if res.nights == 1 else 'nachten'}"
    info = [f"{persons} pers", nights]
    if res.channel:
        info.append(res.channel)
    details = []
    if res.phone:
        details.append(f"Telefoon: {res.phone}")
    if res.email:
        details.append(f"E-mail: {res.email}")
    if res.notice:
        details.append(f"Notitie: {res.notice}")
    details.append(f"Smoobu ID: {res.id}")
    period = f"{res.arrival:%d-%m} {res.check_in:%H:%M} t/m {res.departure:%d-%m} {res.check_out:%H:%M}"
    return [
        CalendarEvent(
            start=res.arrival,
            end=res.arrival + timedelta(days=1),
            summary=f"🟢 {res.check_in:%H:%M} Aankomst {res.guest_name or 'gast'} · {' · '.join(info)}",
            description="\n".join([f"Verblijf: {period}", *details]),
            location=res.apartment_name,
            uid=f"smoobu-{res.id}-in",
        ),
        CalendarEvent(
            start=res.departure,
            end=res.departure + timedelta(days=1),
            summary=f"🔴 {res.check_out:%H:%M} Vertrek {res.guest_name or 'gast'}",
            description="\n".join([f"Verblijf: {period}", *details]),
            location=res.apartment_name,
            uid=f"smoobu-{res.id}-out",
        ),
    ]


def _event(res: Reservation, include_apartment: bool) -> CalendarEvent:
    lines = []
    if include_apartment and res.apartment_name:
        lines.append(f"Accommodatie: {res.apartment_name}")
    if not res.is_blocked:
        guests = f"{res.adults} volw."
        if res.children:
            guests += f", {res.children} kind."
        lines.append(f"Gasten: {guests}")
        lines.append(f"Nachten: {res.nights}")
        if res.channel:
            lines.append(f"Kanaal: {res.channel}")
        if res.reference:
            lines.append(f"Referentie: {res.reference}")
        if res.phone:
            lines.append(f"Telefoon: {res.phone}")
        if res.email:
            lines.append(f"E-mail: {res.email}")
        if res.price is not None:
            paid = " (betaald)" if str(res.price_paid).lower() in ("yes", "1", "true") else ""
            lines.append(f"Prijs: € {res.price:.2f}{paid}")
        lines.append(
            f"Check-in {res.check_in:%H:%M} · check-out {res.check_out:%H:%M}"
        )
    if res.notice:
        lines.append(f"Notitie: {res.notice}")
    lines.append(f"Smoobu ID: {res.id}")

    summary = res.title
    if include_apartment and res.apartment_name:
        summary = f"{res.apartment_name}: {summary}"

    return CalendarEvent(
        start=res.start,
        end=res.end,
        summary=summary,
        description="\n".join(lines),
        location=res.apartment_name,
        uid=f"smoobu-{res.id}",
    )


class SmoobuCalendar(SmoobuEntity, CalendarEntity):
    """Bookings calendar."""

    def __init__(self, coordinator: SmoobuCoordinator, apartment_id: int | None) -> None:
        super().__init__(
            coordinator,
            "bookings" if apartment_id is not None else "all_bookings",
            apartment_id,
        )

    @property
    def event(self) -> CalendarEvent | None:
        """Current or next booking."""
        now = dt_util.now()
        candidates = [
            r for r in self.coordinator.reservations_for(self.apartment_id) if r.end > now
        ]
        if not candidates:
            return None
        res = min(candidates, key=lambda r: r.start)
        return _event(res, self.apartment_id is None)

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        data = self.coordinator.data
        reservations = self.coordinator.reservations_for(self.apartment_id)
        # Outside the polled window? Fetch that range directly from Smoobu.
        if data and (
            start_date.date() < data.window_start or end_date.date() > data.window_end
        ):
            try:
                fetched = await self.coordinator.async_fetch_range(
                    start_date.date(), end_date.date()
                )
                if self.apartment_id is not None:
                    fetched = [r for r in fetched if r.apartment_id == self.apartment_id]
                reservations = fetched
            except SmoobuError:
                pass
        return [
            _event(r, self.apartment_id is None)
            for r in reservations
            if r.start < end_date and r.end > start_date
        ]


class SmoobuMovementsCalendar(SmoobuEntity, CalendarEntity):
    """Arrivals and departures as separate all-day items (per apartment)."""

    def __init__(self, coordinator: SmoobuCoordinator, apartment_id: int) -> None:
        super().__init__(coordinator, "movements", apartment_id)

    def _events_between(self, reservations, start: date, end: date) -> list[CalendarEvent]:
        events: list[CalendarEvent] = []
        for res in reservations:
            for ev in _movement_events(res):
                if start <= ev.start < end:
                    events.append(ev)
        events.sort(key=lambda e: (e.start, 0 if "Vertrek" in e.summary else 1))
        return events

    @property
    def event(self) -> CalendarEvent | None:
        today = dt_util.now().date()
        events = self._events_between(
            self.coordinator.reservations_for(self.apartment_id),
            today,
            today + timedelta(days=400),
        )
        return events[0] if events else None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        data = self.coordinator.data
        reservations = self.coordinator.reservations_for(self.apartment_id)
        if data and (
            start_date.date() < data.window_start or end_date.date() > data.window_end
        ):
            try:
                fetched = await self.coordinator.async_fetch_range(
                    start_date.date() - timedelta(days=60), end_date.date()
                )
                reservations = [r for r in fetched if r.apartment_id == self.apartment_id]
            except SmoobuError:
                pass
        return self._events_between(reservations, start_date.date(), end_date.date() + timedelta(days=1))
