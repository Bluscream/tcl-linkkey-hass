"""Explicit carrier-balance refresh button."""

from __future__ import annotations

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import Ik41ConfigEntry
from .coordinator import Ik41Coordinator
from .entity import Ik41Entity


class RefreshAllowanceButton(Ik41Entity, ButtonEntity):
    """Allow the user to request the known USSD balance flow manually."""

    _attr_name = "Refresh carrier allowance"
    _attr_icon = "mdi:refresh"

    def __init__(self, coordinator: Ik41Coordinator) -> None:
        super().__init__(coordinator, "refresh_allowance")

    async def async_press(self) -> None:
        """Run the bounded USSD menu sequence; no arbitrary USSD commands are exposed."""
        await self.coordinator.async_refresh_allowance()


class RebootButton(Ik41Entity, ButtonEntity):
    """Restart the modem, the same as the web UI's reboot action."""

    _attr_name = "Restart"
    _attr_device_class = ButtonDeviceClass.RESTART
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: Ik41Coordinator) -> None:
        super().__init__(coordinator, "reboot")

    async def async_press(self) -> None:
        """Ask the modem to reboot; it drops off the network for about a minute."""
        await self.coordinator.client.async_reboot()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: Ik41ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the allowance refresh and restart buttons."""
    coordinator = entry.runtime_data
    async_add_entities([RefreshAllowanceButton(coordinator), RebootButton(coordinator)])
