"""Binary sensors for the modem's connection and roaming status."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import Ik41ConfigEntry
from .codes import is_roaming
from .coordinator import Ik41Coordinator
from .entity import Ik41Entity

DESCRIPTIONS = (
    BinarySensorEntityDescription(
        key="connected",
        name="Mobile data connected",
        icon="mdi:wan",
        entity_category=None,
    ),
    BinarySensorEntityDescription(
        key="roaming",
        name="Roaming",
        icon="mdi:earth",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


class Ik41BinarySensor(Ik41Entity, BinarySensorEntity):
    """Represent a modem state with strict value interpretation."""

    entity_description: BinarySensorEntityDescription

    def __init__(
        self, coordinator: Ik41Coordinator, description: BinarySensorEntityDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Return a boolean only for known modem state values."""
        values = (
            self.coordinator.data.system_status
            if self.entity_description.key == "connected"
            else self.coordinator.data.network_info
        )
        field = "ConnectionStatus" if self.entity_description.key == "connected" else "Roaming"
        value = values.get(field)
        if field == "ConnectionStatus":
            if value in (2, "2"):
                return True
            if value in (0, "0"):
                return False
            return None
        return is_roaming(value)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: Ik41ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up modem binary sensors."""
    async_add_entities(
        [Ik41BinarySensor(entry.runtime_data, description) for description in DESCRIPTIONS]
    )
