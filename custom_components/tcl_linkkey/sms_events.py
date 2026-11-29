"""Detect new received SMS messages without publishing inbox state or history."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, cast

from homeassistant.core import HomeAssistant

from .api import Ik41ApiClient, Ik41ApiError
from .const import DOMAIN

if TYPE_CHECKING:
    from . import Ik41ConfigEntry

_LOGGER = logging.getLogger(__name__)
_MAX_CONTACT_PAGES = 10
_MAX_THREAD_PAGES = 20
_RECEIVED_TYPES = {0, 1, 5}  # received, unread, and flash messages in this firmware


class SmsEventTracker:
    """Track latest thread message ids and fire an event only for new inbox messages."""

    def __init__(self, hass: HomeAssistant, entry: Ik41ConfigEntry) -> None:
        self._hass = hass
        self._entry = entry
        self._latest_by_contact: dict[str, int] = {}
        self._baseline_ready = False

    async def async_update(self, client: Ik41ApiClient) -> None:
        """Read contact summaries and retrieve details only for changed threads."""
        contacts = await self._async_get_all_contacts(client)
        if not self._baseline_ready:
            for contact in contacts:
                contact_id = _as_int(contact.get("ContactId"))
                latest_id = _as_int(contact.get("SMSId"))
                if contact_id is not None and latest_id is not None:
                    self._latest_by_contact[str(contact_id)] = latest_id
            self._baseline_ready = True
            return

        for contact in contacts:
            contact_id = _as_int(contact.get("ContactId"))
            current_id = _as_int(contact.get("SMSId"))
            if contact_id is None or current_id is None:
                continue
            key = str(contact_id)
            previous_id = self._latest_by_contact.get(key)
            if previous_id is None:
                if _is_received(contact):
                    await self._async_fire_message(contact, contact_id, current_id, client)
                self._latest_by_contact[key] = current_id
                continue
            if current_id <= previous_id:
                if current_id < previous_id:
                    self._latest_by_contact[key] = current_id
                continue

            messages = await self._async_get_new_messages(
                client, contact, contact_id, previous_id, current_id
            )
            for message in messages:
                message_id = _as_int(message.get("SMSId"))
                if message_id is not None and _is_received(message):
                    await self._async_fire_message(message, contact_id, message_id, client, contact)
            message_ids = [
                message_id
                for message in messages
                if (message_id := _as_int(message.get("SMSId"))) is not None
            ]
            self._latest_by_contact[key] = max(current_id, *message_ids)

    async def _async_get_all_contacts(self, client: Ik41ApiClient) -> list[dict[str, object]]:
        first = await client.async_get_sms_contacts(0)
        contacts = _records(first.get("SMSContactList"))
        page_count = min(max(_as_int(first.get("TotalPageCount")) or 1, 1), _MAX_CONTACT_PAGES)
        for page in range(1, page_count):
            response = await client.async_get_sms_contacts(page)
            contacts.extend(_records(response.get("SMSContactList")))
        return contacts

    async def _async_get_new_messages(
        self,
        client: Ik41ApiClient,
        summary: dict[str, object],
        contact_id: int,
        previous_id: int,
        current_id: int,
    ) -> list[dict[str, object]]:
        """Read thread pages when a summary changes; fall back to its newest row."""
        try:
            first = await client.async_get_sms_content(contact_id, 0)
            messages = _records(first.get("SMSContentList"))
            page_count = min(
                max(_as_int(first.get("TotalPageCount")) or 1, 1),
                _MAX_THREAD_PAGES,
            )
            for page in range(1, page_count):
                response = await client.async_get_sms_content(contact_id, page)
                messages.extend(_records(response.get("SMSContentList")))
            newer = [
                message
                for message in messages
                if (message_id := _as_int(message.get("SMSId"))) is not None
                and previous_id < message_id <= current_id
            ]
            return sorted(
                newer or [summary],
                key=lambda message: _as_int(message.get("SMSId")) or 0,
            )
        except Ik41ApiError as err:
            _LOGGER.warning("Could not read changed SMS thread (%s)", type(err).__name__)
            return [summary]

    async def _async_fire_message(
        self,
        message: dict[str, object],
        contact_id: int,
        sms_id: int,
        client: Ik41ApiClient,
        summary: dict[str, object] | None = None,
    ) -> None:
        """Fire a transient event with the new message, never store it as entity state."""
        summary = summary or message
        text = message.get("SMSContent")
        if not isinstance(text, str) or not text:
            try:
                detail = await client.async_get_single_sms(sms_id)
                text = detail.get("SMSContent")
            except Ik41ApiError as err:
                _LOGGER.debug("SMS %s body could not be read (%s)", sms_id, type(err).__name__)
                text = None
        sender = message.get("PhoneNumber") or summary.get("PhoneNumber")
        received_at = message.get("SMSTime") or summary.get("SMSTime")
        sms_type = _as_int(message.get("SMSType"))
        self._hass.bus.async_fire(
            f"{DOMAIN}_sms_received",
            {
                "entry_id": self._entry.entry_id,
                "device_name": self._entry.title,
                "contact_id": contact_id,
                "sms_id": sms_id,
                "sender": sender if isinstance(sender, str) else None,
                "message": text if isinstance(text, str) else None,
                "received_at": received_at if isinstance(received_at, str) else None,
                "unread": True if sms_type == 1 else False if sms_type == 0 else None,
            },
        )


def _records(value: object) -> list[dict[str, object]]:
    """Narrow API arrays to object records."""
    if not isinstance(value, list):
        return []
    return [cast(dict[str, object], record) for record in value if isinstance(record, dict)]


def _as_int(value: object) -> int | None:
    """Convert modem numeric values without accepting booleans."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _is_received(message: dict[str, object]) -> bool:
    """Ignore outgoing, failed, report, and draft entries."""
    return _as_int(message.get("SMSType")) in _RECEIVED_TYPES
