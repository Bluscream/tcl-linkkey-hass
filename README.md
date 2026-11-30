<p align="center"><img src="docs/banner.png" alt="TCL LinkKey IK41 for Home Assistant" width="100%"></p>

# TCL LinkKey IK41 for Home Assistant

A native Home Assistant integration for the **TCL LinkKey IK41** USB LTE stick (default `http://192.168.51.1`).
It talks directly to the stick's local `/jrd/webapi` JSON-RPC API: no add-on, MQTT broker or cloud account.

## Installation

### Marketplace (formerly HACS)

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Bluscream&repository=tcl-linkkey-hass&category=integration)

Click the badge, or scan this code on a phone that is signed in to Home Assistant:

<img src="docs/install-qr.png" alt="QR code for the my.home-assistant.io install link" width="160">

Manually: **Settings → Marketplace → ⋮ → Custom repositories**, add
`https://github.com/Bluscream/tcl-linkkey-hass` with category **Integration**, then install
**TCL LinkKey IK41**. A new integration is usable right away; updates need a Home Assistant restart.

### Manual copy

Copy `custom_components/tcl_linkkey` to `<config>/custom_components/tcl_linkkey` and restart Home Assistant.

### Setup

[![Open your Home Assistant instance and start setting up TCL LinkKey IK41.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=tcl_linkkey)

**Settings → Devices & services → Add integration → TCL LinkKey IK41**. Enter the modem URL; the
password is only needed if your stick's web UI asks for one.

## Entities

| Entity | State | Attributes |
|---|---|---|
| Carrier and network | operator name | network/radio, status and safe device fields (IMSI/ICCID/MSISDN/IMEI removed) |
| Network type | `lte`, `umts`, … (enum) | – |
| Signal strength | 0–5 bars | `rsrp`, `rsrq`, `rssi`, `sinr` |
| SIM status | `ready`, `pin_required`, … (enum, diagnostic) | PIN/PUK state and remaining tries |
| Modem cycle data used | data size | connection (WAN IP, speeds, uptime), usage record, usage settings |
| Unread SMS | count | SMS storage |
| Remaining mobile data | GB | total, valid until, last check, last error |
| Remaining mobile data percentage | % | – (use this one on a gauge card) |
| Remaining units | count | total, percentage |
| Allowance valid until | date | – |
| Mobile data connected / Roaming | on/off | – |
| Modem reachable | on/off (diagnostic) | – |
| Refresh carrier allowance / Restart | buttons | – |

### When the stick is off

A router used as failover (e.g. a FRITZ!Box with the stick as its USB backup) often powers the
stick only while the backup connection is in use. That is treated as a normal state, not an error:

- **Modem reachable** turns off; live readings (signal, network, SIM, connection, SMS) and the
  buttons become unavailable until the stick answers again.
- The carrier allowance sensors keep the last checked values; they cannot change while the stick
  is off. The last reading is stored, so it also survives Home Assistant restarts.
- The integration keeps polling at the normal interval and picks the stick up on its own once the
  router powers it.

Numeric modem status codes are decoded with the tables from the stick's own web UI
(`codes.py`); every decoded attribute keeps the raw number as `<Field>_code`. Note the stick
reports `Roaming: 0` when roaming and `1` on the home network.

The carrier allowance is read via USSD (`*100#` → `2` → `3`, German Vodafone CallYa menu) at most
once an hour, so the history graph shows how the allowance declines. The parser expects that
carrier's German reply; other carriers can still use the `send_ussd` service.

## Events

The initial coordinator sample establishes a baseline; it does not emit startup connection or SMS events. SMS IDs are tracked in memory while the integration is loaded, so messages received while Home Assistant is offline are not replayed as new events after restart. Connection events are polled, not pushed by the modem.

Example disconnection automation:

```yaml
alias: Notify when backup modem disconnects
triggers:
  - trigger: event
    event_type: tcl_linkkey_disconnected
actions:
  - action: script.notify
    data:
      message: "The IK41 backup modem disconnected."
```

Example new-SMS automation:

```yaml
alias: Notify for new modem SMS
triggers:
  - trigger: event
    event_type: tcl_linkkey_sms_received
actions:
  - action: script.notify
    data:
      message: >-
        SMS from {{ trigger.event.data.sender }}:
        {{ trigger.event.data.message }}
```

The SMS event includes the message body so automations can act on it. The integration does not copy SMS bodies into sensor state or attributes, but downstream automations may retain them if configured to do so.

The exhaustion event is transition-only: it fires when a previously positive carrier allowance is observed as zero. It depends on the hourly USSD allowance check, so it is not an instantaneous threshold alarm.

## Synchronous USSD service

Use `tcl_linkkey.send_ussd` as a response service. Replies are returned in `response_variable`; when the carrier presents a known menu, pass its choices in order in the same call:

```yaml
actions:
  - action: tcl_linkkey.send_ussd
    data:
      code: "*100#"
      responses:
        - "2"
        - "3"
    response_variable: ussd
  - action: script.notify
    data:
      message: "Carrier replied: {{ ussd.messages[-1].text }}"
```

The response contains `code`, `messages` (each has a result `type` and reply `text`), `complete`, and `awaiting_input`. A menu needing more choices returns `awaiting_input: true` if the supplied list runs out. Because the modem exchange is synchronous and a USSD dialog is stateful, supply the full expected response sequence in one service call. Input is limited to 1–32 digits, `*`, or `#`; at most eight replies are accepted, and the exchange has a 120-second upper bound. No arbitrary non-USSD modem commands are exposed.

## Carrier allowance sensors

The supplied modem capture shows the carrier's interactive sequence `*100#`, then choices `2`, `3`. This flow is checked automatically at most once an hour, and can also be run with the refresh button. The parser returns remaining/total units, remaining/total data, and expiry date without retaining or logging raw replies. A failed balance check leaves ordinary modem sensors available and preserves the last successful reading.

**Carrier menus can change.** Disable automatic checks in the integration options if the carrier changes its menu or the response format. The synchronous service can also be used for a different menu sequence.

## Session and transport notes

- The router serves its UI and API over plain HTTP on the local network. The firmware's request token and XOR transformation are obfuscation, not transport encryption; use only on a trusted LAN.
- The stick's web server drops kept-alive connections, so the integration opens a fresh connection per request.
- The modem may allow only one active administrative session. Initial configuration and re-login can end the browser's modem UI session.
- The API has no public specification. This integration is matched to the IK41 firmware `IK41_EP_02.00_03`; related JRD devices may use different methods, authentication constants, or response semantics.
- Network type, SIM, PIN, connection and SMS status codes are decoded using the web UI's own constant tables; the radio band is still a raw firmware code. `Speed_Dl`/`Speed_Ul` are the modem's raw reported values; their unit is not confirmed by the captured UI/API.
- `HUseData` is the modem's own reset-cycle counter; the carrier's actual remaining quota comes from USSD and may not reconcile exactly with modem counters.
- Received SMS events use modem message IDs to detect changes. The first poll seeds a baseline; event tracking is in-memory and begins anew after HA restart.

## Development and tests

`tests/test_api.py` covers firmware encoding, carrier reply parsing, invalid replies, and the full USSD menu flow with fixture responses. Tests never send codes to the live carrier.
