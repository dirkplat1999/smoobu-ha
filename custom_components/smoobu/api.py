"""Async client for the Smoobu API (HMAC-SHA256 authentication)."""

from __future__ import annotations

import base64
from datetime import UTC, date, datetime
import hashlib
import hmac
import json
import logging
from typing import Any
from urllib.parse import quote
import uuid

import aiohttp
from yarl import URL

from .const import BASE_URL

_LOGGER = logging.getLogger(__name__)

EMPTY_BODY_HASH = hashlib.sha256(b"").hexdigest()


class SmoobuError(Exception):
    """Generic Smoobu API error."""


class SmoobuAuthError(SmoobuError):
    """Authentication failed (bad key/secret, clock skew, revoked key)."""


class SmoobuRateLimitError(SmoobuError):
    """Rate limit (700 req/min) exceeded."""


def _encode(value: Any) -> str:
    """RFC 3986 encoding (space -> %20, [] -> %5B%5D)."""
    if isinstance(value, bool):
        value = "true" if value else "false"
    elif isinstance(value, (date, datetime)):
        value = value.strftime("%Y-%m-%d")
    return quote(str(value), safe="-_.~")


def build_query(params: dict[str, Any] | None) -> str:
    """Build a canonical query string, sorted by key.

    List values become repeated ``key[]=value`` pairs.
    """
    if not params:
        return ""
    pairs: list[tuple[str, str]] = []
    for key, value in params.items():
        if value is None:
            continue
        if isinstance(value, (list, tuple)):
            name = key if key.endswith("[]") else f"{key}[]"
            pairs.extend((_encode(name), _encode(item)) for item in value)
        else:
            pairs.append((_encode(key), _encode(value)))
    pairs.sort(key=lambda p: p[0])
    return "&".join(f"{k}={v}" for k, v in pairs)


def sign_request(
    *,
    api_key: str,
    api_secret: str,
    method: str,
    path: str,
    query: str,
    body: bytes,
    timestamp: str,
    nonce: str,
) -> str:
    """Return the Base64 HMAC-SHA256 signature for a request."""
    body_hash = hashlib.sha256(body).hexdigest() if body else EMPTY_BODY_HASH
    canonical = "\n".join(
        [method.upper(), path, query, timestamp, nonce, body_hash, api_key]
    )
    digest = hmac.new(
        api_secret.encode(), canonical.encode(), hashlib.sha256
    ).digest()
    return base64.b64encode(digest).decode()


class SmoobuClient:
    """Minimal async Smoobu API client."""

    def __init__(
        self, session: aiohttp.ClientSession, api_key: str, api_secret: str
    ) -> None:
        self._session = session
        self._api_key = api_key.strip()
        self._api_secret = api_secret.strip()

    async def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json_body: Any | None = None,
    ) -> Any:
        query = build_query(params)
        body = (
            json.dumps(json_body, separators=(",", ":")).encode()
            if json_body is not None
            else b""
        )
        timestamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        nonce = str(uuid.uuid4())
        headers = {
            "X-API-Key": self._api_key,
            "X-Timestamp": timestamp,
            "X-Nonce": nonce,
            "X-Signature": sign_request(
                api_key=self._api_key,
                api_secret=self._api_secret,
                method=method,
                path=path,
                query=query,
                body=body,
                timestamp=timestamp,
                nonce=nonce,
            ),
            "Accept": "application/json",
            "Cache-Control": "no-cache",
        }
        if json_body is not None:
            headers["Content-Type"] = "application/json"

        raw_url = f"{BASE_URL}{path}" + (f"?{query}" if query else "")
        url = URL(raw_url, encoded=True)  # keep our exact encoding (signed)

        try:
            async with self._session.request(
                method,
                url,
                headers=headers,
                data=body if body else None,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                text = await resp.text()
                if resp.status == 401:
                    raise SmoobuAuthError(f"401 Unauthorized: {text[:300]}")
                if resp.status == 403:
                    raise SmoobuAuthError(f"403 Forbidden: {text[:300]}")
                if resp.status == 429:
                    raise SmoobuRateLimitError("Smoobu rate limit exceeded")
                if resp.status >= 400:
                    raise SmoobuError(
                        f"{method} {path} -> HTTP {resp.status}: {text[:500]}"
                    )
                if not text:
                    return {}
                try:
                    return json.loads(text)
                except ValueError as err:
                    raise SmoobuError(f"Invalid JSON from {path}") from err
        except (aiohttp.ClientError, TimeoutError) as err:
            raise SmoobuError(f"Connection error to Smoobu: {err}") from err

    # ---------- account / apartments ----------

    async def get_me(self) -> dict[str, Any]:
        return await self._request("GET", "/api/me")

    async def get_apartments(self) -> list[dict[str, Any]]:
        data = await self._request("GET", "/api/apartments")
        return data.get("apartments", []) or []

    # ---------- reservations ----------

    async def get_reservations(
        self,
        *,
        departure_from: date | None = None,
        arrival_to: date | None = None,
        apartment_id: int | None = None,
        show_cancellation: bool = False,
        exclude_blocked: bool = False,
    ) -> list[dict[str, Any]]:
        """Fetch all reservations (all pages) overlapping a date window."""
        params: dict[str, Any] = {"pageSize": 100}
        if departure_from:
            params["departureFrom"] = departure_from
        if arrival_to:
            params["arrivalTo"] = arrival_to
        if apartment_id:
            params["apartmentId"] = apartment_id
        if show_cancellation:
            params["showCancellation"] = True
        if exclude_blocked:
            params["excludeBlocked"] = True

        bookings: list[dict[str, Any]] = []
        page = 1
        while True:
            params["page"] = page
            data = await self._request("GET", "/api/reservations", params)
            bookings.extend(data.get("bookings", []) or [])
            page_count = int(data.get("page_count") or 1)
            if page >= page_count or page >= 50:
                break
            page += 1
        return bookings

    async def get_reservation(self, reservation_id: int) -> dict[str, Any]:
        return await self._request("GET", f"/api/reservations/{reservation_id}")

    # ---------- messages ----------

    async def get_messages(
        self, reservation_id: int, only_guest: bool = True
    ) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        page = 1
        while True:
            data = await self._request(
                "GET",
                f"/api/reservations/{reservation_id}/messages",
                {"page": page, "onlyRelatedToGuest": only_guest},
            )
            messages.extend(data.get("messages", []) or [])
            page_count = int(data.get("page_count") or 1)
            if page >= page_count or page >= 20:
                break
            page += 1
        return messages

    async def get_threads(self, page_size: int = 50) -> dict[str, Any]:
        return await self._request(
            "GET", "/api/threads", {"page_number": 1, "page_size": page_size}
        )

    async def send_message_to_guest(
        self, reservation_id: int, message: str, subject: str | None = None
    ) -> Any:
        body: dict[str, Any] = {"messageBody": message}
        if subject:
            body["subject"] = subject
        return await self._request(
            "POST",
            f"/api/reservations/{reservation_id}/messages/send-message-to-guest",
            json_body=body,
        )

    async def send_message_to_host(
        self,
        reservation_id: int,
        message: str,
        subject: str | None = None,
        internal: bool = False,
    ) -> Any:
        body: dict[str, Any] = {"messageBody": message, "internal": internal}
        if subject:
            body["subject"] = subject
        return await self._request(
            "POST",
            f"/api/reservations/{reservation_id}/messages/send-message-to-host",
            json_body=body,
        )

    # ---------- webhooks ----------

    async def list_webhooks(self) -> list[dict[str, Any]]:
        data = await self._request("GET", "/api/users/webhooks")
        return data.get("webhooks", []) or []

    async def create_webhook(self, url: str) -> dict[str, Any]:
        return await self._request(
            "POST", "/api/users/webhooks", json_body={"webhookUrl": url}
        )

    async def delete_webhook(self, webhook_id: int | str) -> None:
        await self._request("DELETE", f"/api/users/webhooks/{webhook_id}")
