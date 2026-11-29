"""Config flow for the TCL LinkKey IK41."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from yarl import URL

from .api import AuthenticationError, Ik41ApiClient, Ik41ApiError, create_modem_session
from .const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONF_USSD_ENABLED,
    DEFAULT_HOST,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MIN_SCAN_INTERVAL,
)


class Ik41ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Configure one locally reachable IK41 modem."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                host = _normalize_host(user_input[CONF_HOST])
                await self.async_set_unique_id(host)
                self._abort_if_unique_id_configured()
                async with create_modem_session() as session:
                    client = Ik41ApiClient(session, host, user_input.get(CONF_PASSWORD, ""))
                    await client.async_ensure_session()
                    info = await client.async_get("GetSystemInfo")
                if info.get("DeviceName") != "IK41":
                    errors["base"] = "not_ik41"
                else:
                    return self.async_create_entry(
                        title="TCL LinkKey IK41",
                        data={CONF_HOST: host, CONF_PASSWORD: user_input.get(CONF_PASSWORD, "")},
                        options={
                            CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                            CONF_USSD_ENABLED: bool(user_input[CONF_USSD_ENABLED]),
                        },
                    )
            except AuthenticationError:
                errors["base"] = "invalid_auth"
            except (Ik41ApiError, ValueError):
                errors["base"] = "cannot_connect"

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST, default=DEFAULT_HOST): str,
                    vol.Optional(CONF_PASSWORD, default=""): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                    vol.Required(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): _number(
                        MIN_SCAN_INTERVAL, 3600, "s"
                    ),
                    vol.Required(CONF_USSD_ENABLED, default=True): bool,
                }
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> Ik41OptionsFlow:
        """Return the options flow."""
        return Ik41OptionsFlow()


class Ik41OptionsFlow(OptionsFlow):
    """Adjust polling and carrier-menu settings."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        entry = self.config_entry
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SCAN_INTERVAL,
                        default=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                    ): _number(MIN_SCAN_INTERVAL, 3600, "s"),
                    vol.Required(
                        CONF_USSD_ENABLED,
                        default=entry.options.get(CONF_USSD_ENABLED, True),
                    ): bool,
                }
            ),
        )


def _number(minimum: int, maximum: int, unit: str) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=1,
            unit_of_measurement=unit,
            mode=NumberSelectorMode.BOX,
        )
    )


def _normalize_host(value: str) -> str:
    """Accept only a plain HTTP(S) origin (no credentials, query or path)."""
    url = URL(value.strip())
    if url.scheme not in {"http", "https"} or not url.host or url.user or url.password:
        raise ValueError("Host must be an HTTP(S) origin without credentials")
    if url.path not in {"", "/"} or url.query_string or url.fragment:
        raise ValueError("Host must not contain a path, query, or fragment")
    return str(url.with_path("").with_query(None).with_fragment(None))
