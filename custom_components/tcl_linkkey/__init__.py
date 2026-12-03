"""TCL LinkKey IK41 integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .api import Ik41ApiClient, create_modem_session
from .const import CONF_HOST, CONF_PASSWORD, DOMAIN
from .coordinator import Ik41Coordinator
from .services import async_setup_services

type Ik41ConfigEntry = ConfigEntry[Ik41Coordinator]

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON]


async def async_setup(hass: HomeAssistant, config: dict[str, object]) -> bool:
    """Register integration-level services before entries are loaded."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: Ik41ConfigEntry) -> bool:
    """Set up the modem and its entities from a config entry."""
    session = create_modem_session()
    client = Ik41ApiClient(session, entry.data[CONF_HOST], entry.data.get(CONF_PASSWORD, ""))
    try:
        # No up-front connection check: an unreachable modem (e.g. powered only while it is the
        # router's active backup) is a normal state that the coordinator reports, not a failure.
        coordinator = Ik41Coordinator(hass, entry, client)
        await coordinator.async_load_allowance()
    except BaseException:
        await session.close()
        raise
    entry.async_on_unload(session.close)
    # Start as "unreachable" with the stored allowance and probe the modem in the
    # background: awaiting the first refresh made Home Assistant's startup wait out the
    # 10 s request timeout whenever the stick is unpowered, which is its normal state.
    coordinator.data = coordinator.offline_data()
    entry.async_create_background_task(
        hass, coordinator.async_refresh(), f"{DOMAIN} first refresh {entry.title}"
    )
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: Ik41ConfigEntry) -> None:
    """Reload when integration options are changed."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: Ik41ConfigEntry) -> bool:
    """Unload modem entities."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
