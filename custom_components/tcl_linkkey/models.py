"""Typed models for modem coordinator data."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Allowance:
    """Parsed values returned by the carrier's USSD balance menu."""

    remaining_units: int | None = None
    total_units: int | None = None
    remaining_data_gb: float | None = None
    total_data_gb: float | None = None
    valid_until: str | None = None
    checked_at: str | None = None


@dataclass(frozen=True, slots=True)
class ModemData:
    """Snapshot of the independently polled modem endpoints."""

    system_info: dict[str, object]
    system_status: dict[str, object]
    network_info: dict[str, object]
    connection_state: dict[str, object]
    usage_record: dict[str, object]
    usage_settings: dict[str, object]
    sim_status: dict[str, object]
    sms_storage: dict[str, object]
    allowance: Allowance | None
    allowance_error: str | None = None
