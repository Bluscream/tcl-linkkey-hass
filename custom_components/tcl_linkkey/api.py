"""Async client for the TCL/JRD JSON-RPC interface."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import UTC, datetime
from typing import cast

import aiohttp
from yarl import URL

from .const import (
    DEFAULT_USSD_CODE,
    DEFAULT_USSD_MENU,
    USSD_CHECK_REMAIN_CREDIT,
    USSD_RESULT_DONE,
    USSD_RESULT_MORE,
    USSD_SEND_PENDING,
)
from .models import Allowance

_LOGGER = logging.getLogger(__name__)

# These are firmware constants, not credentials: both are present in the modem's
# own JavaScript bundle and are shared by this TCL/JRD firmware family.
_VERIFICATION_KEY = "KSDHSDFOGQ5WERYTUIQWERTYUISDFG1HJZXCVCXBN2GDSMNDHKVKFsVBNf"
_ENCRYPTION_KEY = "e5dl12XYVggihggafXWf0f2YSf2Xngd1"
_DEFAULT_USERNAME = "admin"
_JSON = dict[str, object]


class Ik41ApiError(Exception):
    """Base error for modem API and transport failures."""


class AuthenticationError(Ik41ApiError):
    """The modem refused the configured credentials."""


class CannotConnectError(Ik41ApiError):
    """The modem could not be reached or returned invalid data."""


class UssdError(Ik41ApiError):
    """The carrier balance menu did not complete as expected."""


def encrypt(value: str) -> str:
    """Match the UTF-16 code-unit obfuscation used by the modem's web UI."""
    if not value:
        return ""
    encoded = value.encode("utf-16-le", errors="surrogatepass")
    units = (encoded[index] | encoded[index + 1] << 8 for index in range(0, len(encoded), 2))
    output: list[str] = []
    for index, codepoint in enumerate(units):
        key_code = ord(_ENCRYPTION_KEY[index % len(_ENCRYPTION_KEY)])
        output.append(chr((key_code & 0xF0) | ((codepoint & 0x0F) ^ (key_code & 0x0F))))
        output.append(chr((key_code & 0xF0) | ((codepoint >> 4) ^ (key_code & 0x0F))))
    return "".join(output)


def parse_allowance(message: str) -> Allowance:
    """Parse the German balance reply seen on this carrier's USSD menu."""
    unit_match = re.search(
        r"noch\s+(\d+)\s+von\s+(\d+)\s+Einheiten\b.*?bis\s+zum\s+(\d{2}\.\d{2}\.\d{4})",
        message,
        re.IGNORECASE | re.DOTALL,
    )
    data_match = re.search(
        r"(?:und\s+)?([\d.,]+)\s+von\s+([\d.,]+)\s*(GB|MB)\b.*?bis\s+zum\s+(\d{2}\.\d{2}\.\d{4})",
        message,
        re.IGNORECASE | re.DOTALL,
    )
    if not unit_match and not data_match:
        raise UssdError("Carrier USSD reply did not match the expected balance format")

    def as_gb(number: str, unit: str) -> float:
        value = float(number.replace(",", "."))
        return value if unit.upper() == "GB" else value / 1024

    return Allowance(
        remaining_units=int(unit_match[1]) if unit_match else None,
        total_units=int(unit_match[2]) if unit_match else None,
        remaining_data_gb=as_gb(data_match[1], data_match[3]) if data_match else None,
        total_data_gb=as_gb(data_match[2], data_match[3]) if data_match else None,
        valid_until=(data_match[4] if data_match else unit_match[3] if unit_match else None),
        checked_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )


def create_modem_session() -> aiohttp.ClientSession:
    """Create a session that opens a fresh socket per request.

    The IK41's embedded web server silently drops kept-alive sockets, so any reused
    pooled connection (including Home Assistant's shared session) fails with
    ServerDisconnected on the following call; a ``Connection: close`` header is not enough.
    """
    return aiohttp.ClientSession(connector=aiohttp.TCPConnector(force_close=True))


class Ik41ApiClient:
    """Talk to one local modem using its own JRD HTTP API."""

    def __init__(self, session: aiohttp.ClientSession, host: str, password: str) -> None:
        self._session = session
        self._base_url = URL(host).with_path("/jrd/webapi")
        self._password = password
        self._token: str | None = None

    async def async_login(self) -> None:
        """Log in once and retain the encoded request-verification token."""
        try:
            result = await self._async_call(
                "Login",
                {"UserName": encrypt(_DEFAULT_USERNAME), "Password": encrypt(self._password)},
                authenticated=False,
            )
        except AuthenticationError:
            raise
        except CannotConnectError:
            raise
        except Ik41ApiError as err:
            raise AuthenticationError("Modem login failed; check the password") from err
        token = result.get("token")
        if not isinstance(token, (str, int)) or not str(token):
            raise AuthenticationError("Modem login response did not contain a session token")
        self._token = encrypt(str(token))

    async def async_ensure_session(self) -> None:
        """Log in only when the modem requires it; many IK41 units run without a password."""
        state = await self._async_call("GetLoginState", {}, authenticated=False)
        if state.get("State") in (1, "1"):
            return
        if not self._password:
            raise AuthenticationError("Modem requires a password but none is configured")
        await self.async_login()

    async def async_get(self, method: str) -> _JSON:
        """Call a read-only API method."""
        return await self._async_call(method, {})

    async def async_refresh_allowance(self) -> Allowance:
        """Run the configured carrier menu and parse its final balance response."""
        result = await self.async_send_ussd(DEFAULT_USSD_CODE, list(DEFAULT_USSD_MENU))
        if result["awaiting_input"]:
            # The balance screen still offers "* back / # main menu", so the carrier
            # keeps the session open; close it so the next check starts cleanly.
            await self.async_end_ussd()
        if not result["messages"]:
            raise UssdError("Carrier USSD menu returned no reply")
        final_message = result["messages"][-1]["text"]
        if not isinstance(final_message, str):
            raise UssdError("Carrier USSD reply did not contain text")
        return parse_allowance(final_message)

    async def async_send_ussd(self, code: str, responses: list[str]) -> dict[str, object]:
        """Run a bounded USSD exchange and return every modem reply synchronously."""
        _validate_ussd_code(code)
        if len(responses) > 8:
            raise UssdError("A USSD exchange may contain at most eight menu replies")
        for response in responses:
            _validate_ussd_code(response)

        try:
            async with asyncio.timeout(120):
                await self._async_call(
                    "SendUSSD",
                    {"UssdContent": code, "UssdType": USSD_CHECK_REMAIN_CREDIT},
                )
                result = await self._async_wait_ussd_result()
                messages = [_ussd_message(result)]
                for response in responses:
                    if _as_int(result.get("UssdType")) != USSD_RESULT_MORE:
                        break
                    await self._async_call(
                        "SendUSSD",
                        {"UssdContent": response, "UssdType": USSD_RESULT_MORE},
                    )
                    result = await self._async_wait_ussd_result()
                    messages.append(_ussd_message(result))
                result_type = _as_int(result.get("UssdType"))
                return {
                    "code": code,
                    "messages": messages,
                    "complete": result_type == USSD_RESULT_DONE,
                    "awaiting_input": result_type == USSD_RESULT_MORE,
                }
        except Ik41ApiError:
            raise
        except TimeoutError as err:
            raise UssdError("USSD exchange exceeded its 120-second limit") from err
        except (aiohttp.ClientError, json.JSONDecodeError) as err:
            raise CannotConnectError("USSD request failed") from err

    async def async_reboot(self) -> None:
        """Reboot the modem (the web UI's SetDeviceReboot call)."""
        await self._async_call("SetDeviceReboot", {})

    async def async_end_ussd(self) -> None:
        """Close an open USSD menu session; a failure here is not worth surfacing."""
        try:
            await self._async_call("SetUSSDEnd", {})
        except Ik41ApiError as err:
            _LOGGER.debug("Could not end USSD session (%s)", type(err).__name__)

    async def async_get_sms_contacts(self, page: int = 0) -> _JSON:
        """Read one page of inbox contact summaries (the modem's SMS overview)."""
        return await self._async_call("GetSMSContactList", {"Page": page})

    async def async_get_sms_content(self, contact_id: int, page: int = 0) -> _JSON:
        """Read one page of messages in a contact thread."""
        return await self._async_call("GetSMSContentList", {"Page": page, "ContactId": contact_id})

    async def async_get_single_sms(self, sms_id: int) -> _JSON:
        """Read the full content of one SMS when its list row is abbreviated."""
        return await self._async_call("GetSingleSMS", {"SMSId": sms_id})

    async def _async_wait_ussd_result(self) -> _JSON:
        """Poll the modem's async USSD result endpoint for at most 30 seconds."""
        for attempt in range(6):
            if attempt:
                await asyncio.sleep(5)
            result = await self._async_call("GetUSSDSendResult", {})
            if _as_int(result.get("SendState")) != USSD_SEND_PENDING:
                return result
        raise UssdError("Timed out waiting for the modem's USSD response")

    async def _async_call(
        self,
        method: str,
        params: dict[str, object],
        *,
        authenticated: bool = True,
    ) -> _JSON:
        headers = {
            "Content-Type": "application/json",
            "Referer": str(self._base_url.with_path("/")),
            "_TclRequestVerificationKey": _VERIFICATION_KEY,
            "_TclRequestVerificationToken": self._token
            if authenticated and self._token
            else "null",
        }
        payload = {"jsonrpc": "2.0", "method": method, "params": params, "id": "1.1"}
        try:
            async with self._session.post(
                self._base_url.with_query(api=method),
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as response:
                response.raise_for_status()
                body = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, json.JSONDecodeError) as err:
            raise CannotConnectError(f"Modem API request {method} failed") from err
        if not isinstance(body, dict):
            raise CannotConnectError(f"Modem API request {method} returned an invalid response")
        if "error" in body:
            error = body["error"]
            if method == "Login":
                raise AuthenticationError("Modem rejected the login")
            code = error.get("code") if isinstance(error, dict) else "unknown"
            raise Ik41ApiError(f"Modem API request {method} returned error {code}")
        result = body.get("result")
        if not isinstance(result, dict):
            raise CannotConnectError(f"Modem API request {method} returned no result")
        return cast(_JSON, result)


def _as_int(value: object) -> int | None:
    """Convert a JSON numeric string without accepting booleans."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _validate_ussd_code(value: str) -> None:
    """Reject empty, oversized, or non-modem USSD input before sending it."""
    if not 1 <= len(value) <= 32 or re.fullmatch(r"[0-9*#]+", value) is None:
        raise UssdError("USSD codes and menu replies must be 1-32 digits, * or # characters")


def _ussd_message(result: _JSON) -> dict[str, object]:
    """Return only the decoded modem reply and result type, not protocol internals."""
    text = result.get("UssdContent")
    return {
        "type": _as_int(result.get("UssdType")),
        "text": text if isinstance(text, str) else None,
    }
