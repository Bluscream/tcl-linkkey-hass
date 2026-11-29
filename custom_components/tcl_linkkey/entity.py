"""Shared entity helpers."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import Ik41Coordinator


class Ik41Entity(CoordinatorEntity[Ik41Coordinator]):
    """Base class that groups all entities under the same modem device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: Ik41Coordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{key}_{coordinator.entry.entry_id}"
        info = coordinator.data.system_info
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.entry.unique_id or coordinator.entry.entry_id)},
            name=coordinator.entry.title,
            manufacturer="TCL Communication",
            model=str(info.get("DeviceName") or "LinkKey IK41"),
            sw_version=str(info.get("SwVersion") or "").strip() or None,
            hw_version=str(info.get("HwVersion") or "").strip() or None,
        )
