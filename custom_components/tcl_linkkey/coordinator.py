"""Poll the IK41 and retain last-known allowance readings safely."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict, fields
from datetime import UTC, datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import CannotConnectError, Ik41ApiClient, Ik41ApiError, UssdError, parse_allowance
from .codes import SIM_STATE, decode, is_roaming
from .const import (
    CONF_SCAN_INTERVAL,
    CONF_USSD_ENABLED,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_USSD_INTERVAL,
    DOMAIN,
    MIN_SCAN_INTERVAL,
)
from .models import Allowance, ModemData
from .sms_events import SmsEventTracker

_LOGGER = logging.getLogger(__name__)
_STORE_VERSION = 1


class Ik41Coordinator(DataUpdateCoordinator[ModemData]):
    """Fetch status endpoints serially; keep USSD independent of sensor polling."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: Ik41ApiClient) -> None:
        self.client = client
        self.entry = entry
        self._allowance: Allowance | None = None
        self._last_ussd: datetime | None = None
        self._allowance_error: str | None = None
        self._ussd_lock = asyncio.Lock()
        self._last_connected: bool | None = None
        self._last_roaming: bool | None = None
        self._last_network_identity: tuple[str | None, str | None, str | None] | None = None
        self._last_sim_state: str | int | None = None
        self._sms_events = SmsEventTracker(hass, entry)
        self._reachable: bool | None = None
        self._store: Store[dict[str, object]] = Store(
            hass, _STORE_VERSION, f"{DOMAIN}.{entry.entry_id}.allowance"
        )
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} ({entry.title})",
            update_interval=timedelta(
                seconds=max(
                    MIN_SCAN_INTERVAL,
                    int(entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
                )
            ),
        )

    async def async_refresh_allowance(self) -> None:
        """Manually run the carrier check and expose errors without losing other sensors."""
        try:
            await self._async_update_allowance(force=True)
        except Ik41ApiError as err:
            self._allowance_error = str(err)
            _LOGGER.warning("Manual carrier balance refresh failed (%s)", type(err).__name__)
        await self.async_request_refresh()

    async def async_load_allowance(self) -> None:
        """Restore the last carrier allowance, so it survives restarts while the modem is off."""
        stored = await self._store.async_load()
        if not isinstance(stored, dict):
            return
        values = {f.name: stored.get(f.name) for f in fields(Allowance)}
        try:
            self._allowance = Allowance(**values)
        except TypeError:
            _LOGGER.debug("Ignoring unreadable stored allowance")

    def _offline_data(self) -> ModemData:
        """Snapshot for an unreachable modem: no live values, last allowance kept."""
        return ModemData(
            system_info={},
            system_status={},
            network_info={},
            connection_state={},
            usage_record={},
            usage_settings={},
            sim_status={},
            sms_storage={},
            allowance=self._allowance,
            allowance_error=self._allowance_error,
            reachable=False,
        )

    async def _async_update_data(self) -> ModemData:
        """Collect API snapshots without allowing a USSD failure to hide core sensors."""
        try:
            data = await self._async_read_modem()
        except CannotConnectError:
            # Expected when the router powers the stick only during a failover: report it as
            # unreachable instead of failing, so the last allowance stays visible.
            if self._reachable is not False:
                _LOGGER.info("Modem not reachable; keeping last known allowance")
            self._reachable = False
            return self._offline_data()
        if self._reachable is False:
            _LOGGER.info("Modem reachable again")
        self._reachable = True
        return data

    async def _async_read_modem(self) -> ModemData:
        try:
            await self.client.async_ensure_session()
            system_info = await self.client.async_get("GetSystemInfo")
            system_status = await self.client.async_get("GetSystemStatus")
            network_info = await self.client.async_get("GetNetworkInfo")
            connection_state = await self.client.async_get("GetConnectionState")
            usage_record = await self.client.async_get("GetUsageRecord")
            usage_settings = await self.client.async_get("GetUsageSettings")
            sim_status = await self.client.async_get("GetSimStatus")
            sms_storage = await self.client.async_get("GetSMSStorageState")
        except CannotConnectError:
            raise
        except Ik41ApiError as err:
            raise UpdateFailed("Unable to read modem status") from err

        self._fire_state_events(system_status, network_info, sim_status)
        try:
            await self._sms_events.async_update(self.client)
        except Ik41ApiError as err:
            _LOGGER.warning("Could not check for new SMS (%s)", type(err).__name__)

        if self.entry.options.get(CONF_USSD_ENABLED, True) and self._ussd_due():
            try:
                await self._async_update_allowance()
            except (Ik41ApiError, TimeoutError) as err:
                self._allowance_error = str(err)
                _LOGGER.warning("Carrier allowance refresh failed (%s)", type(err).__name__)

        return ModemData(
            system_info=system_info,
            system_status=system_status,
            network_info=network_info,
            connection_state=connection_state,
            usage_record=usage_record,
            usage_settings=usage_settings,
            sim_status=sim_status,
            sms_storage=sms_storage,
            allowance=self._allowance,
            allowance_error=self._allowance_error,
        )

    def _ussd_due(self) -> bool:
        if self._last_ussd is None:
            return True
        return datetime.now(UTC) - self._last_ussd >= timedelta(seconds=DEFAULT_USSD_INTERVAL)

    async def _async_update_allowance(self, *, force: bool = False) -> None:
        async with self._ussd_lock:
            if not force and not self._ussd_due():
                return
            try:
                allowance = await self.client.async_refresh_allowance()
            finally:
                self._last_ussd = datetime.now(UTC)
            self._set_allowance(allowance)
            self._allowance_error = None

    def _save_allowance(self) -> None:
        if self._allowance is not None:
            self._store.async_delay_save(lambda: asdict(self._allowance), 5)

    async def async_send_ussd(self, code: str, responses: list[str]) -> dict[str, object]:
        """Run one response-bearing USSD exchange without racing allowance polling."""
        allowance_updated = False
        async with self._ussd_lock:
            result = await self.client.async_send_ussd(code, responses)
            replies = result.get("messages")
            if isinstance(replies, list) and replies and isinstance(replies[-1], dict):
                text = replies[-1].get("text")
                if isinstance(text, str):
                    try:
                        allowance = parse_allowance(text)
                    except UssdError:
                        pass
                    else:
                        self._set_allowance(allowance)
                        self._last_ussd = datetime.now(UTC)
                        self._allowance_error = None
                        allowance_updated = True
        if allowance_updated:
            await self.async_request_refresh()
        return result

    def _set_allowance(self, allowance: Allowance) -> None:
        """Update allowance state and fire only the exhausted transition."""
        previous = self._allowance
        self._allowance = allowance
        self._save_allowance()
        if (
            previous is not None
            and previous.remaining_data_gb is not None
            and previous.remaining_data_gb > 0
            and allowance.remaining_data_gb is not None
            and allowance.remaining_data_gb <= 0
        ):
            self.hass.bus.async_fire(
                f"{DOMAIN}_data_exhausted",
                {
                    "entry_id": self.entry.entry_id,
                    "device_name": self.entry.title,
                    "remaining_data_gb": allowance.remaining_data_gb,
                    "total_data_gb": allowance.total_data_gb,
                    "valid_until": allowance.valid_until,
                    "checked_at": allowance.checked_at,
                },
            )

    def _fire_state_events(
        self,
        system_status: dict[str, object],
        network_info: dict[str, object],
        sim_status: dict[str, object],
    ) -> None:
        """Fire event-bus notifications only for known state transitions."""
        checked_at = datetime.now(UTC).isoformat(timespec="seconds")
        raw_connection = system_status.get("ConnectionStatus")
        connected = _as_bool_state(raw_connection, connected_state=2)
        if connected is not None:
            previous = self._last_connected
            self._last_connected = connected
            if previous is not None and previous != connected:
                self.hass.bus.async_fire(
                    f"{DOMAIN}_{'connected' if connected else 'disconnected'}",
                    {
                        "entry_id": self.entry.entry_id,
                        "device_name": self.entry.title,
                        "connected": connected,
                        "connection_status": raw_connection,
                        "clear_code": system_status.get("ClearCode"),
                        "checked_at": checked_at,
                    },
                )

        network_name = _as_text(network_info.get("NetworkName"))
        plmn = _as_text(network_info.get("PLMN"))
        network_type = _as_text(network_info.get("NetworkType"))
        identity = (network_name, plmn, network_type)
        if any(value is not None for value in identity):
            previous_identity = self._last_network_identity
            self._last_network_identity = identity
            if previous_identity is not None and previous_identity != identity:
                self.hass.bus.async_fire(
                    f"{DOMAIN}_network_changed",
                    {
                        "entry_id": self.entry.entry_id,
                        "device_name": self.entry.title,
                        "previous": {
                            "carrier": previous_identity[0],
                            "plmn": previous_identity[1],
                            "network_type": previous_identity[2],
                        },
                        "current": {
                            "carrier": network_name,
                            "plmn": plmn,
                            "network_type": network_type,
                        },
                        "checked_at": checked_at,
                    },
                )

        roaming = is_roaming(network_info.get("Roaming"))
        if roaming is not None:
            previous_roaming = self._last_roaming
            self._last_roaming = roaming
            if previous_roaming is not None and previous_roaming != roaming:
                self.hass.bus.async_fire(
                    f"{DOMAIN}_{'roaming_started' if roaming else 'roaming_ended'}",
                    {
                        "entry_id": self.entry.entry_id,
                        "device_name": self.entry.title,
                        "roaming": roaming,
                        "checked_at": checked_at,
                    },
                )

        raw_sim_state = sim_status.get("SIMState")
        sim_state = _as_state_code(raw_sim_state)
        if sim_state is not None:
            previous_sim_state = self._last_sim_state
            self._last_sim_state = sim_state
            if previous_sim_state is not None and previous_sim_state != sim_state:
                self.hass.bus.async_fire(
                    f"{DOMAIN}_sim_state_changed",
                    {
                        "entry_id": self.entry.entry_id,
                        "device_name": self.entry.title,
                        "previous_state_code": previous_sim_state,
                        "previous_state": decode(SIM_STATE, previous_sim_state),
                        "state_code": sim_state,
                        "state": decode(SIM_STATE, sim_state),
                        "checked_at": checked_at,
                    },
                )


def _as_bool_state(value: object, *, connected_state: int) -> bool | None:
    """Map only the observed on/off values; preserve unknown protocol states."""
    state = _as_state_code(value)
    if state is None:
        return None
    if state == connected_state or state == str(connected_state):
        return True
    if state == 0 or state == "0":
        return False
    return None


def _as_text(value: object) -> str | None:
    """Normalize modem identity fields for transition comparison and event data."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    text = str(value).strip()
    return text or None


def _as_state_code(value: object) -> str | int | None:
    """Accept integral modem codes as strings or integers, but not booleans."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None
