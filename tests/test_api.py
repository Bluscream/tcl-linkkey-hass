"""Tests for firmware encoding and carrier balance parsing."""

from __future__ import annotations

import sys
import unittest
from importlib import import_module
from pathlib import Path
from types import ModuleType

package = ModuleType("_tcl_linkkey_under_test")
package.__path__ = [str(Path(__file__).parents[1] / "custom_components" / "tcl_linkkey")]  # type: ignore[attr-defined]
sys.modules[package.__name__] = package

aiohttp = ModuleType("aiohttp")
aiohttp.ClientError = type("ClientError", (Exception,), {})  # type: ignore[attr-defined]
aiohttp.ClientTimeout = type("ClientTimeout", (), {})  # type: ignore[attr-defined]
aiohttp.ClientSession = type("ClientSession", (), {})  # type: ignore[attr-defined]
sys.modules.setdefault("aiohttp", aiohttp)

yarl = ModuleType("yarl")
yarl.URL = type("URL", (), {})  # type: ignore[attr-defined]
sys.modules.setdefault("yarl", yarl)

homeassistant = ModuleType("homeassistant")
homeassistant.__path__ = []  # type: ignore[attr-defined]
sys.modules.setdefault("homeassistant", homeassistant)
ha_core = ModuleType("homeassistant.core")
ha_core.HomeAssistant = type("HomeAssistant", (), {})  # type: ignore[attr-defined]
sys.modules.setdefault("homeassistant.core", ha_core)

_api = import_module("_tcl_linkkey_under_test.api")
_sms_events = import_module("_tcl_linkkey_under_test.sms_events")
UssdError = _api.UssdError
encrypt = _api.encrypt
parse_allowance = _api.parse_allowance
SmsEventTracker = _sms_events.SmsEventTracker


class FakeUssdClient(_api.Ik41ApiClient):
    """Supply recorded USSD states to the real menu state machine."""

    def __init__(self, responses: list[dict[str, object]] | None = None) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.responses = responses or [
            {"UssdType": 2},
            {"UssdType": 2},
            {
                "UssdType": 1,
                "UssdContent": (
                    "Du kannst noch 200 von 200 Einheiten mindestens bis zum 26.12.2026 "
                    "und 524 von 525 GB mindestens bis zum 26.12.2026 nutzen."
                ),
            },
        ]

    async def _async_call(
        self, method: str, params: dict[str, object], *, authenticated: bool = True
    ) -> dict[str, object]:
        self.calls.append((method, params))
        return {}

    async def _async_wait_ussd_result(self) -> dict[str, object]:
        return self.responses.pop(0)


class FakeEventBus:
    """Capture events fired by the tracker."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, object]]] = []

    def async_fire(self, event_type: str, event_data: dict[str, object]) -> None:
        self.events.append((event_type, event_data))


class FakeSmsClient:
    """Return controlled modem snapshots at the HTTP client boundary."""

    def __init__(self, contacts: list[dict[str, object]]) -> None:
        self.contacts = contacts
        self.thread_messages: dict[int, list[dict[str, object]]] = {}

    async def async_get_sms_contacts(self, page: int) -> dict[str, object]:
        return {"SMSContactList": self.contacts, "TotalPageCount": 1}

    async def async_get_sms_content(self, contact_id: int, page: int) -> dict[str, object]:
        return {
            "SMSContentList": self.thread_messages.get(contact_id, []),
            "TotalPageCount": 1,
        }

    async def async_get_single_sms(self, sms_id: int) -> dict[str, object]:
        return {"SMSContent": ""}


class FakeEntry:
    """Small config-entry shape used by event tests."""

    entry_id = "entry-test"
    title = "Test modem"


class ProtocolHelpersTests(unittest.TestCase):
    """Cover pure helper behavior without touching the modem."""

    def test_encrypt_is_deterministic_and_expands_utf16_code_units(self) -> None:
        self.assertEqual(encrypt("admin"), encrypt("admin"))
        self.assertEqual(len(encrypt("admin")), 10)
        self.assertEqual(len(encrypt("a😀")), 6)

    def test_parse_allowance_from_carrier_format(self) -> None:
        balance = parse_allowance(
            "Du kannst noch 200 von 200 Einheiten mindestens bis zum 26.12.2026 "
            "und 524 von 525 GB mindestens bis zum 26.12.2026 nutzen."
        )

        self.assertEqual(balance.remaining_units, 200)
        self.assertEqual(balance.total_units, 200)
        self.assertEqual(balance.remaining_data_gb, 524)
        self.assertEqual(balance.total_data_gb, 525)
        self.assertEqual(balance.valid_until, "26.12.2026")
        self.assertIsNotNone(balance.checked_at)

    def test_parse_allowance_accepts_megabytes_and_comma_decimal(self) -> None:
        balance = parse_allowance("Noch 1,5 von 2,0 MB bis zum 26.12.2026")

        self.assertAlmostEqual(balance.remaining_data_gb or 0, 1.5 / 1024)
        self.assertAlmostEqual(balance.total_data_gb or 0, 2 / 1024)

    def test_parse_allowance_rejects_unrecognized_carrier_reply(self) -> None:
        with self.assertRaises(UssdError):
            parse_allowance("Guthaben-Abfrage momentan nicht möglich")


class UssdFlowTests(unittest.IsolatedAsyncioTestCase):
    """Test the carrier menu using captured response shapes only."""

    async def test_sends_the_known_menu_and_parses_final_balance(self) -> None:
        client = FakeUssdClient()

        balance = await client.async_refresh_allowance()

        self.assertEqual(
            client.calls,
            [
                ("SendUSSD", {"UssdContent": "*100#", "UssdType": 1}),
                ("SendUSSD", {"UssdContent": "2", "UssdType": 2}),
                ("SendUSSD", {"UssdContent": "3", "UssdType": 2}),
            ],
        )
        self.assertEqual(balance.remaining_data_gb, 524)
        self.assertEqual(balance.remaining_units, 200)

    async def test_open_menu_returns_prompt_without_sending_unrequested_choice(self) -> None:
        client = FakeUssdClient([{"UssdType": 2, "UssdContent": "choose an option"}])

        result = await client.async_send_ussd("*100#", [])

        self.assertTrue(result["awaiting_input"])
        self.assertFalse(result["complete"])
        self.assertEqual(len(client.calls), 1)

    async def test_rejects_invalid_ussd_input_before_network_access(self) -> None:
        client = FakeUssdClient()

        with self.assertRaises(UssdError):
            await client.async_send_ussd("*100#; reboot", [])

        self.assertEqual(client.calls, [])


class SmsEventTests(unittest.IsolatedAsyncioTestCase):
    """Check baseline suppression and new incoming message events."""

    async def test_only_new_incoming_sms_fires_after_startup_baseline(self) -> None:
        bus = FakeEventBus()
        hass = type("FakeHass", (), {"bus": bus})()
        entry = FakeEntry()
        client = FakeSmsClient(
            [
                {
                    "ContactId": 7,
                    "SMSId": 100,
                    "SMSType": 0,
                    "SMSContent": "old message",
                    "PhoneNumber": "sender",
                    "SMSTime": "2026-11-29 12:00:00",
                }
            ]
        )
        tracker = SmsEventTracker(hass, entry)

        await tracker.async_update(client)
        self.assertEqual(bus.events, [])

        new_message = {
            "ContactId": 7,
            "SMSId": 101,
            "SMSType": 1,
            "SMSContent": "new message",
            "PhoneNumber": "sender",
            "SMSTime": "2026-11-29 12:05:00",
            "UnreadCount": 1,
        }
        client.contacts = [new_message]
        client.thread_messages[7] = [
            {
                "SMSId": 100,
                "SMSType": 0,
                "SMSContent": "old message",
                "PhoneNumber": "sender",
                "SMSTime": "2026-11-29 12:00:00",
            },
            new_message,
        ]

        await tracker.async_update(client)

        self.assertEqual(len(bus.events), 1)
        self.assertEqual(bus.events[0][0], "tcl_linkkey_sms_received")
        self.assertEqual(bus.events[0][1]["sms_id"], 101)
        self.assertEqual(bus.events[0][1]["message"], "new message")

    async def test_delivery_report_does_not_fire_received_sms_event(self) -> None:
        bus = FakeEventBus()
        hass = type("FakeHass", (), {"bus": bus})()
        client = FakeSmsClient([{"ContactId": 7, "SMSId": 100, "SMSType": 0}])
        tracker = SmsEventTracker(hass, FakeEntry())
        await tracker.async_update(client)
        client.contacts = [{"ContactId": 7, "SMSId": 101, "SMSType": 4}]
        client.thread_messages[7] = [{"SMSId": 101, "SMSType": 4, "SMSContent": "report"}]

        await tracker.async_update(client)

        self.assertEqual(bus.events, [])


if __name__ == "__main__":
    unittest.main()
