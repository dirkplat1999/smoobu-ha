"""Constants for the Smoobu integration."""

from __future__ import annotations

DOMAIN = "smoobu"
BASE_URL = "https://login.smoobu.com"

CONF_API_KEY = "api_key"
CONF_API_SECRET = "api_secret"
CONF_WEBHOOK_ID = "webhook_id"
CONF_SMOOBU_WEBHOOK_ID = "smoobu_webhook_id"

CONF_SCAN_INTERVAL = "scan_interval"
CONF_DAYS_PAST = "days_past"
CONF_DAYS_FUTURE = "days_future"
CONF_SHOW_BLOCKED = "show_blocked"
CONF_USE_WEBHOOK = "use_webhook"
CONF_DEFAULT_CHECK_IN = "default_check_in"
CONF_DEFAULT_CHECK_OUT = "default_check_out"

DEFAULT_SCAN_INTERVAL = 10  # minutes
DEFAULT_DAYS_PAST = 30
DEFAULT_DAYS_FUTURE = 365
DEFAULT_SHOW_BLOCKED = True
DEFAULT_USE_WEBHOOK = False
DEFAULT_CHECK_IN = "15:00"
DEFAULT_CHECK_OUT = "11:00"

EVENT_NEW_MESSAGE = "smoobu_new_message"
EVENT_NEW_RESERVATION = "smoobu_new_reservation"
EVENT_WEBHOOK = "smoobu_webhook"

SERVICE_SEND_MESSAGE = "send_message"
SERVICE_GET_MESSAGES = "get_messages"
SERVICE_REFRESH = "refresh"

ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_RESERVATION_ID = "reservation_id"
ATTR_MESSAGE = "message"
ATTR_SUBJECT = "subject"
ATTR_RECIPIENT = "recipient"
ATTR_INTERNAL = "internal"
ATTR_ONLY_GUEST = "only_guest"

MESSAGE_TYPE_INBOX = 1  # received (from guest / channel)
MESSAGE_TYPE_OUTBOX = 2  # sent by host
