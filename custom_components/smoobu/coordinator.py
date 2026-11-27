"""Data coordinator for Smoobu."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import SmoobuAuthError, SmoobuClient, SmoobuError
from .const import (
    CONF_DAYS_FUTURE,
    CONF_DAYS_PAST,
    CONF_DEFAULT_CHECK_IN,
    CONF_DEFAULT_CHECK_OUT,
    CONF_SCAN_INTERVAL,
    CONF_SHOW_BLOCKED,
    DEFAULT_CHECK_IN,
    DEFAULT_CHECK_OUT,
    DEFAULT_DAYS_FUTURE,
    DEFAULT_DAYS_PAST,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SHOW_BLOCKED,
    DOMAIN,
    EVENT_NEW_MESSAGE,
    EVENT_NEW_RESERVATION,
)

_LOGGER = logging.getLogger(__name__)


def _parse_date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _parse_time(value: Any, fallback: str) -> time:
    for candidate in (value, fallback):
        if not candidate:
            continue
        try:
            hh, mm = str(candidate).strip()[:5].split(":")
            return time(int(hh), int(mm))
        except (ValueError, TypeError):
            continue
    return time(12, 0)


@dataclass
class Reservation:
    """Normalised Smoobu reservation."""

    id: int
    reference: str | None
    type: str | None
    apartment_id: int | None
    apartment_name: str | None
    channel: str | None
    guest_name: str
    email: str | None
    phone: str | None
    adults: int
    children: int
    arrival: date
    departure: date
    check_in: time
    check_out: time
    notice: str | None
    price: float | None
    price_paid: str | None
    prepayment: float | None
    prepayment_paid: str | None
    deposit: float | None
    language: str | None
    guest_app_url: str | None
    is_blocked: bool
    created_at: str | None
    modified_at: str | None
    raw: dict[str, Any] = field(repr=False, default_factory=dict)

    @property
    def nights(self) -> int:
        return (self.departure - self.arrival).days

    @property
    def is_cancelled(self) -> bool:
        return (self.type or "").lower().startswith("cancel")

    @property
    def start(self) -> datetime:
        return datetime.combine(
            self.arrival, self.check_in, tzinfo=dt_util.get_default_time_zone()
        )

    @property
    def end(self) -> datetime:
        return datetime.combine(
            self.departure, self.check_out, tzinfo=dt_util.get_default_time_zone()
        )

    @property
    def title(self) -> str:
        if self.is_blocked:
            return f"Geblokkeerd{f' – {self.guest_name}' if self.guest_name else ''}"
        name = self.guest_name or "Onbekende gast"
        if self.channel:
            return f"{name} ({self.channel})"
        return name

    def as_dict(self) -> dict[str, Any]:
        """Serializable summary (for attributes / service responses)."""
        return {
            "reservation_id": self.id,
            "reference": self.reference,
            "apartment_id": self.apartment_id,
            "apartment": self.apartment_name,
            "guest": self.guest_name,
            "channel": self.channel,
            "arrival": self.arrival.isoformat(),
            "departure": self.departure.isoformat(),
            "check_in": self.check_in.strftime("%H:%M"),
            "check_out": self.check_out.strftime("%H:%M"),
            "nights": self.nights,
            "adults": self.adults,
            "children": self.children,
            "email": self.email,
            "phone": self.phone,
            "price": self.price,
            "price_paid": self.price_paid,
            "notice": self.notice,
            "language": self.language,
            "guest_app_url": self.guest_app_url,
            "blocked": self.is_blocked,
            "type": self.type,
        }

    @classmethod
    def from_api(
        cls, data: dict[str, Any], check_in_default: str, check_out_default: str
    ) -> Reservation | None:
        arrival = _parse_date(data.get("arrival"))
        departure = _parse_date(data.get("departure"))
        if not arrival or not departure or not data.get("id"):
            return None
        apartment = data.get("apartment") or {}
        channel = data.get("channel") or {}

        def _num(key: str) -> float | None:
            try:
                return float(data[key]) if data.get(key) not in (None, "") else None
            except (TypeError, ValueError):
                return None

        def _int(key: str) -> int:
            try:
                return int(data.get(key) or 0)
            except (TypeError, ValueError):
                return 0

        return cls(
            id=int(data["id"]),
            reference=data.get("reference-id"),
            type=data.get("type"),
            apartment_id=apartment.get("id"),
            apartment_name=apartment.get("name"),
            channel=channel.get("name"),
            guest_name=(data.get("guest-name") or "").strip(),
            email=data.get("email"),
            phone=data.get("phone"),
            adults=_int("adults"),
            children=_int("children"),
            arrival=arrival,
            departure=departure,
            check_in=_parse_time(data.get("check-in"), check_in_default),
            check_out=_parse_time(data.get("check-out"), check_out_default),
            notice=data.get("notice"),
            price=_num("price"),
            price_paid=data.get("price-paid"),
            prepayment=_num("prepayment"),
            prepayment_paid=data.get("prepayment-paid"),
            deposit=_num("deposit"),
            language=data.get("language"),
            guest_app_url=data.get("guest-app-url"),
            is_blocked=bool(data.get("is-blocked-booking")),
            created_at=data.get("created-at") or data.get("createdAt"),
            modified_at=data.get("modified-at") or data.get("modifiedAt"),
            raw=data,
        )


@dataclass
class SmoobuData:
    """Snapshot of everything we poll."""

    apartments: dict[int, str]
    reservations: list[Reservation]
    threads: list[dict[str, Any]]
    unread_messages: int
    window_start: date
    window_end: date


type SmoobuConfigEntry = ConfigEntry["SmoobuCoordinator"]


class SmoobuCoordinator(DataUpdateCoordinator[SmoobuData]):
    """Polls Smoobu for apartments, reservations and message threads."""

    config_entry: SmoobuConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: SmoobuConfigEntry, client: SmoobuClient
    ) -> None:
        minutes = int(entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=max(1, minutes)),
        )
        self.client = client
        self._known_reservation_ids: set[int] | None = None
        self._latest_message_ids: dict[Any, Any] | None = None

    # ---- options helpers ----
    @property
    def opt_days_past(self) -> int:
        return int(self.config_entry.options.get(CONF_DAYS_PAST, DEFAULT_DAYS_PAST))

    @property
    def opt_days_future(self) -> int:
        return int(
            self.config_entry.options.get(CONF_DAYS_FUTURE, DEFAULT_DAYS_FUTURE)
        )

    @property
    def opt_show_blocked(self) -> bool:
        return bool(
            self.config_entry.options.get(CONF_SHOW_BLOCKED, DEFAULT_SHOW_BLOCKED)
        )

    @property
    def opt_check_in(self) -> str:
        return self.config_entry.options.get(CONF_DEFAULT_CHECK_IN, DEFAULT_CHECK_IN)

    @property
    def opt_check_out(self) -> str:
        return self.config_entry.options.get(
            CONF_DEFAULT_CHECK_OUT, DEFAULT_CHECK_OUT
        )

    def normalise(self, bookings: list[dict[str, Any]]) -> list[Reservation]:
        result: list[Reservation] = []
        for raw in bookings:
            res = Reservation.from_api(raw, self.opt_check_in, self.opt_check_out)
            if res is None or res.is_cancelled:
                continue
            if res.is_blocked and not self.opt_show_blocked:
                continue
            result.append(res)
        result.sort(key=lambda r: (r.arrival, r.apartment_name or ""))
        return result

    async def async_fetch_range(self, start: date, end: date) -> list[Reservation]:
        """Fetch reservations for an arbitrary range (calendar browsing)."""
        bookings = await self.client.get_reservations(
            departure_from=start,
            arrival_to=end,
            exclude_blocked=not self.opt_show_blocked,
        )
        return self.normalise(bookings)

    async def _async_update_data(self) -> SmoobuData:
        today = dt_util.now().date()
        window_start = today - timedelta(days=self.opt_days_past)
        window_end = today + timedelta(days=self.opt_days_future)
        try:
            apartments_raw = await self.client.get_apartments()
            bookings = await self.client.get_reservations(
                departure_from=window_start,
                arrival_to=window_end,
                exclude_blocked=not self.opt_show_blocked,
            )
            try:
                threads_data = await self.client.get_threads()
            except SmoobuAuthError:
                raise
            except SmoobuError as err:
                _LOGGER.debug("Could not fetch message threads: %s", err)
                threads_data = {}
        except SmoobuAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except SmoobuError as err:
            raise UpdateFailed(str(err)) from err

        apartments = {
            int(a["id"]): a.get("name") or f"Appartement {a['id']}"
            for a in apartments_raw
            if a.get("id") is not None
        }
        reservations = self.normalise(bookings)
        threads = threads_data.get("threads", []) or []
        try:
            unread = int(threads_data.get("unread_messages") or 0)
        except (TypeError, ValueError):
            unread = 0

        self._fire_change_events(reservations, threads)

        return SmoobuData(
            apartments=apartments,
            reservations=reservations,
            threads=threads,
            unread_messages=unread,
            window_start=window_start,
            window_end=window_end,
        )

    def _fire_change_events(
        self, reservations: list[Reservation], threads: list[dict[str, Any]]
    ) -> None:
        """Fire HA events for new bookings and new messages (not on first run)."""
        ids = {r.id for r in reservations}
        if self._known_reservation_ids is not None:
            for res in reservations:
                if res.id not in self._known_reservation_ids and not res.is_blocked:
                    self.hass.bus.async_fire(EVENT_NEW_RESERVATION, res.as_dict())
        self._known_reservation_ids = ids

        latest: dict[Any, Any] = {}
        for thread in threads:
            booking = thread.get("booking") or {}
            msg = thread.get("latest_message") or {}
            if booking.get("id") is None:
                continue
            latest[booking["id"]] = msg.get("id")
            if (
                self._latest_message_ids is not None
                and msg.get("id") is not None
                and self._latest_message_ids.get(booking["id"]) != msg.get("id")
            ):
                apartment = thread.get("apartment") or {}
                self.hass.bus.async_fire(
                    EVENT_NEW_MESSAGE,
                    {
                        "reservation_id": booking.get("id"),
                        "guest": booking.get("guest_name"),
                        "apartment": apartment.get("name"),
                        "apartment_id": apartment.get("id"),
                        "message_id": msg.get("id"),
                        "subject": msg.get("subject"),
                        "text": (msg.get("text_content") or "")[:2000],
                        "created_at": msg.get("created_at"),
                    },
                )
        self._latest_message_ids = latest

    # ---- helpers used by entities ----
    def reservations_for(self, apartment_id: int | None) -> list[Reservation]:
        if not self.data:
            return []
        if apartment_id is None:
            return self.data.reservations
        return [r for r in self.data.reservations if r.apartment_id == apartment_id]

    def current_reservation(self, apartment_id: int) -> Reservation | None:
        now = dt_util.now()
        for res in self.reservations_for(apartment_id):
            if res.start <= now < res.end and not res.is_blocked:
                return res
        return None

    def next_reservation(self, apartment_id: int | None) -> Reservation | None:
        now = dt_util.now()
        upcoming = [
            r
            for r in self.reservations_for(apartment_id)
            if r.start > now and not r.is_blocked
        ]
        return min(upcoming, key=lambda r: r.start) if upcoming else None
