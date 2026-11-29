"""Meaning of the modem's numeric status codes.

Taken from the IK41 web UI itself (``js/sdk.js`` and ``js/base.js`` served by the modem),
where the same numbers are defined as ``MACRO_*`` / ``SIMLOCK_*`` constants.
"""

from __future__ import annotations

from collections.abc import Mapping

# GetSimStatus.SIMState (MACRO_UIM_STATE_*)
SIM_STATE: Mapping[int, str] = {
    0: "no_sim",
    1: "sim_error",
    2: "pin_required",
    3: "puk_required",
    4: "simlock_required",
    5: "puk_blocked",
    6: "invalid_sim",
    7: "ready",
    11: "initializing",
}

# GetSimStatus.PinState (MACRO_UIM_PIN_STATE_*)
PIN_STATE: Mapping[int, str] = {
    0: "unknown",
    1: "enabled_not_verified",
    2: "enabled_verified",
    3: "disabled",
    4: "blocked",
    5: "permanently_blocked",
}

# GetSimStatus.SIMLockState (SIMLOCK_PERSO_*)
SIMLOCK_STATE: Mapping[int, str] = {
    -1: "none",
    0: "network_pin_required",
    1: "network_subset_pin_required",
    2: "service_provider_pin_required",
    3: "corporate_pin_required",
    4: "phone_sim_pin_required",
    15: "network_puk_required",
    16: "network_subset_puk_required",
    17: "service_provider_puk_required",
    18: "corporate_puk_required",
    19: "phone_sim_puk_required",
    30: "unlock_forbidden",
}

# NetworkType (config.SupportNetworkType index / MACRO_NETWORKTYPE_*)
NETWORK_TYPE: Mapping[int, str] = {
    0: "no_service",
    1: "gprs",
    2: "edge",
    3: "hspa",
    4: "hsupa",
    5: "umts",
    6: "hspa_plus",
    7: "dc_hspa_plus",
    8: "lte",
    9: "lte_plus",
}

# ConnectionStatus (MACRO_PPP_*)
CONNECTION_STATUS: Mapping[int, str] = {
    0: "disconnected",
    1: "connecting",
    2: "connected",
    3: "disconnecting",
}

# SmsState (MACRO_SMS_*)
SMS_STATE: Mapping[int, str] = {
    0: "disabled",
    1: "full",
    2: "normal",
    3: "new_message",
}

# Roaming / Domestic_Roaming (MACRO_ROAM_*): note 0 means roaming, 1 means home network.
ROAMING_ACTIVE = 0
ROAMING_INACTIVE = 1

# ClearCode: the web UI only names these two; others are carrier/3GPP cause codes.
CLEAR_CODE: Mapping[int, str] = {
    0: "none",
    29: "authentication_failure",
    33: "no_service",
}

# Fields decoded in grouped attributes: API field -> code table.
DECODED_FIELDS: Mapping[str, Mapping[int, str]] = {
    "SIMState": SIM_STATE,
    "PinState": PIN_STATE,
    "SIMLockState": SIMLOCK_STATE,
    "NetworkType": NETWORK_TYPE,
    "ConnectionStatus": CONNECTION_STATUS,
    "SmsState": SMS_STATE,
    "ClearCode": CLEAR_CODE,
}


def code(value: object) -> int | None:
    """Return an integral protocol code from an int or numeric string, never a bool."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def decode(table: Mapping[int, str], value: object) -> str | None:
    """Name a code, or ``None`` when the modem sends something the web UI doesn't know."""
    number = code(value)
    return table.get(number) if number is not None else None


def is_roaming(value: object) -> bool | None:
    """Interpret the inverted roaming flag."""
    number = code(value)
    if number == ROAMING_ACTIVE:
        return True
    if number == ROAMING_INACTIVE:
        return False
    return None
