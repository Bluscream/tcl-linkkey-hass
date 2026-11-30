"""Category-level sensors with related modem API values grouped in attributes."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfInformation
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType

from . import Ik41ConfigEntry
from .codes import DECODED_FIELDS, NETWORK_TYPE, SIM_STATE, decode, is_roaming
from .coordinator import Ik41Coordinator
from .entity import Ik41Entity
from .models import Allowance, ModemData

_PRIVATE_SYSTEM_FIELDS = {"imsi", "iccid", "msisdn", "imei", "imeisv", "macaddress", "sn"}
_ROAMING_FIELDS = {"Roaming", "Domestic_Roaming"}

type _Attrs = dict[str, object]


def _api_attributes(values: dict[str, object], *, private: bool = False) -> _Attrs:
    """Keep scalar fields, naming known status codes (raw number kept as ``<field>_code``)."""
    result: _Attrs = {}
    for key, value in values.items():
        if private and key.casefold() in _PRIVATE_SYSTEM_FIELDS:
            continue
        if value is not None and not isinstance(value, (str, int, float, bool)):
            continue
        if isinstance(value, str):
            value = value.strip()
        if key in DECODED_FIELDS:
            result[key] = decode(DECODED_FIELDS[key], value) or value
            result[f"{key}_code"] = value
        elif key in _ROAMING_FIELDS:
            result[key] = is_roaming(value)
            result[f"{key}_code"] = value
        else:
            result[key] = value
    return result


def _numeric(value: object) -> int | float | None:
    """Accept numeric API values without turning invalid strings into state."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        try:
            return float(value) if "." in value else int(value)
        except ValueError:
            return None
    return None


def _percent(remaining: float | None, total: float | None) -> float | None:
    if remaining is None or not total:
        return None
    return round(remaining / total * 100, 1)


def _valid_until(allowance: Allowance | None) -> date | None:
    if allowance is None or allowance.valid_until is None:
        return None
    try:
        return datetime.strptime(allowance.valid_until, "%d.%m.%Y").date()
    except ValueError:
        return None


def _allowance_attrs(data: ModemData) -> _Attrs:
    allowance = data.allowance
    return {
        "last_checked": allowance.checked_at if allowance else None,
        "last_error": data.allowance_error,
    }


@dataclass(frozen=True, kw_only=True)
class Ik41SensorDescription(SensorEntityDescription):
    """Describe how a sensor reads its state and attributes from one snapshot."""

    value_fn: Callable[[ModemData], StateType | date]
    attrs_fn: Callable[[ModemData], _Attrs] | None = None
    # Carrier allowance comes from the last USSD check, so it stays valid while the modem is off.
    available_offline: bool = False


def _allowance_value(
    fn: Callable[[Allowance], StateType | date],
) -> Callable[[ModemData], StateType | date]:
    return lambda data: fn(data.allowance) if data.allowance else None


SENSORS: tuple[Ik41SensorDescription, ...] = (
    Ik41SensorDescription(
        key="carrier_network",
        name="Carrier and network",
        icon="mdi:sim",
        value_fn=lambda d: str(d.network_info.get("NetworkName") or "").strip() or None,
        attrs_fn=lambda d: {
            "network": _api_attributes(d.network_info),
            "status": _api_attributes(d.system_status),
            "device": _api_attributes(d.system_info, private=True),
        },
    ),
    Ik41SensorDescription(
        key="network_type",
        name="Network type",
        icon="mdi:signal-4g",
        device_class=SensorDeviceClass.ENUM,
        options=list(NETWORK_TYPE.values()),
        translation_key="network_type",
        value_fn=lambda d: decode(NETWORK_TYPE, d.network_info.get("NetworkType")),
    ),
    Ik41SensorDescription(
        key="signal_strength",
        name="Signal strength",
        icon="mdi:signal",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: _numeric(d.network_info.get("SignalStrength")),
        attrs_fn=lambda d: {
            "bars_max": 5,
            **{
                key.lower(): _numeric(d.network_info.get(key))
                for key in ("RSRP", "RSRQ", "RSSI", "SINR")
                if _numeric(d.network_info.get(key)) is not None
            },
        },
    ),
    Ik41SensorDescription(
        key="sim_status",
        name="SIM status",
        icon="mdi:sim",
        device_class=SensorDeviceClass.ENUM,
        options=list(SIM_STATE.values()),
        translation_key="sim_status",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: decode(SIM_STATE, d.sim_status.get("SIMState")),
        attrs_fn=lambda d: {"sim": _api_attributes(d.sim_status)},
    ),
    Ik41SensorDescription(
        key="data_usage",
        name="Modem cycle data used",
        icon="mdi:chart-donut",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.GIGABYTES,
        suggested_display_precision=2,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda d: _numeric(d.usage_record.get("HUseData")),
        attrs_fn=lambda d: {
            "connection": _api_attributes(d.connection_state),
            "usage_record": _api_attributes(d.usage_record),
            "usage_settings": _api_attributes(d.usage_settings),
        },
    ),
    Ik41SensorDescription(
        key="sms_unread",
        name="Unread SMS",
        icon="mdi:message-badge",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: _numeric(d.sms_storage.get("UnreadSMSCount")),
        attrs_fn=lambda d: {"storage": _api_attributes(d.sms_storage)},
    ),
    Ik41SensorDescription(
        key="remaining_data",
        available_offline=True,
        name="Remaining mobile data",
        icon="mdi:database-arrow-down",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        suggested_display_precision=2,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_allowance_value(lambda a: a.remaining_data_gb),
        attrs_fn=lambda d: {
            "total_data_gb": d.allowance.total_data_gb if d.allowance else None,
            "valid_until": d.allowance.valid_until if d.allowance else None,
            **_allowance_attrs(d),
        },
    ),
    Ik41SensorDescription(
        key="remaining_data_percent",
        available_offline=True,
        name="Remaining mobile data percentage",
        icon="mdi:gauge",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_allowance_value(lambda a: _percent(a.remaining_data_gb, a.total_data_gb)),
        attrs_fn=_allowance_attrs,
    ),
    Ik41SensorDescription(
        key="remaining_units",
        available_offline=True,
        name="Remaining units",
        icon="mdi:phone-message",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_allowance_value(lambda a: a.remaining_units),
        attrs_fn=lambda d: {
            "total_units": d.allowance.total_units if d.allowance else None,
            "remaining_percent": (
                _percent(d.allowance.remaining_units, d.allowance.total_units)
                if d.allowance
                else None
            ),
            **_allowance_attrs(d),
        },
    ),
    Ik41SensorDescription(
        key="allowance_valid_until",
        available_offline=True,
        name="Allowance valid until",
        icon="mdi:calendar-end",
        device_class=SensorDeviceClass.DATE,
        value_fn=lambda d: _valid_until(d.allowance),
        attrs_fn=_allowance_attrs,
    ),
)


class Ik41Sensor(Ik41Entity, SensorEntity):
    """A modem sensor driven by its description."""

    entity_description: Ik41SensorDescription

    def __init__(self, coordinator: Ik41Coordinator, description: Ik41SensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._available_offline = description.available_offline

    @property
    def native_value(self) -> StateType | date:
        """Read this sensor's state from the latest snapshot."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> _Attrs | None:
        """Group the related raw API fields."""
        attrs_fn = self.entity_description.attrs_fn
        return attrs_fn(self.coordinator.data) if attrs_fn else None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: Ik41ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the modem sensors."""
    coordinator = entry.runtime_data
    async_add_entities(Ik41Sensor(coordinator, description) for description in SENSORS)
