"""Response service for interactive, synchronous USSD exchanges."""

from __future__ import annotations

from typing import TYPE_CHECKING

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .api import Ik41ApiError
from .const import (
    ATTR_ENTRY_ID,
    ATTR_USSD_CODE,
    ATTR_USSD_RESPONSES,
    DOMAIN,
    SERVICE_SEND_USSD,
)

if TYPE_CHECKING:
    from . import Ik41ConfigEntry

_USSD_CHARACTERS = vol.All(
    cv.string,
    vol.Strip,
    vol.Length(min=1, max=32),
    vol.Match(r"^[0-9*#]+$"),
)
_SEND_USSD_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_ENTRY_ID): cv.string,
        vol.Required(ATTR_USSD_CODE): _USSD_CHARACTERS,
        vol.Optional(ATTR_USSD_RESPONSES, default=[]): vol.All(
            cv.ensure_list,
            [_USSD_CHARACTERS],
            vol.Length(max=8),
        ),
    }
)


def async_setup_services(hass: HomeAssistant) -> None:
    """Register the integration's response-only service once."""
    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_USSD,
        _async_send_ussd,
        schema=_SEND_USSD_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )


def _get_entry(hass: HomeAssistant, call: ServiceCall) -> Ik41ConfigEntry:
    """Return the selected loaded modem entry, requiring an id when ambiguous."""
    entries = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
    ]
    wanted = call.data.get(ATTR_ENTRY_ID)
    if wanted:
        entries = [entry for entry in entries if entry.entry_id == wanted]
    if not entries:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="no_loaded_entry",
        )
    if len(entries) > 1:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="entry_required",
        )
    return entries[0]


async def _async_send_ussd(call: ServiceCall) -> ServiceResponse:
    """Send a USSD code, collect replies, and optionally answer menu prompts."""
    entry = _get_entry(call.hass, call)
    try:
        return await entry.runtime_data.coordinator.async_send_ussd(
            call.data[ATTR_USSD_CODE],
            call.data[ATTR_USSD_RESPONSES],
        )
    except Ik41ApiError as err:
        raise HomeAssistantError(str(err)) from err
