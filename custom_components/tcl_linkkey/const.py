"""Constants for the TCL LinkKey IK41 integration."""

from __future__ import annotations

DOMAIN = "tcl_linkkey"
DEFAULT_HOST = "http://192.168.51.1"
DEFAULT_SCAN_INTERVAL = 300
MIN_SCAN_INTERVAL = 60
DEFAULT_USSD_INTERVAL = 60 * 60
DEFAULT_USSD_CODE = "*100#"
DEFAULT_USSD_MENU = ("2", "3")
USSD_CHECK_REMAIN_CREDIT = 1
USSD_RESULT_DONE = 1
USSD_RESULT_MORE = 2
USSD_SEND_PENDING = 1

CONF_HOST = "host"
CONF_PASSWORD = "password"  # noqa: S105 -- this is a config-entry key, not a credential.
CONF_SCAN_INTERVAL = "scan_interval"
CONF_USSD_ENABLED = "ussd_enabled"

SERVICE_SEND_USSD = "send_ussd"
ATTR_ENTRY_ID = "entry_id"
ATTR_USSD_CODE = "code"
ATTR_USSD_RESPONSES = "responses"
