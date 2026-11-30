# TCL LinkKey IK41 – open tasks

## Next up
- [x] Published: https://github.com/Bluscream/tcl-linkkey-hass, release v0.2.0 (2026-11-30).
- [x] README: Marketplace badge + manual steps, `config_flow_start` badge, QR code (`docs/install-qr.png`).
- [x] Branding: `custom_components/tcl_linkkey/brand/` (icon/logo + @2x, source `icon.svg`), `docs/banner.png`.
- [ ] Verify the `hacs_repository` my-link still lands in the built-in Marketplace on HA 2026.11
      (redirect name may have changed with the HACS → Marketplace move).
- [ ] Optionally list it in the Marketplace default catalog (`hacs/default` PR) once it has run a while.
- No GitHub workflows yet; if added: only `workflow_dispatch` active, automatic triggers commented out.

## Compare with maroliar/ha-addon-alcatel-modem (clone: scratchpad `ext/alcatel`)
Add-on = MQTT-publishing Docker add-on for the **HH71** (different XOR key
`e5dl12XYVggihggafXWf0f2YSf2Xngd1`, Vue UI at `/dist/build.js`). Ours = native integration for IK41.

| Add-on feature | Ours |
|---|---|
| WAN IP, operator, connection, RSRP/RSRQ/SINR, uptime, bytes up/down | yes (sensor attributes; signal sensor has rsrp/rsrq/rssi/sinr) |
| Unread SMS count + storage | yes |
| Full SMS inbox as attribute (number, content, time, unread) | **no** – we fire events per new SMS only. Decide: add an opt-in `messages` attribute (privacy: phone numbers/content in the recorder → exclude from recorder via `_unrecorded_attributes`) |
| Reboot button | yes (added 2026-11-30, `button.restart`) |
| Values survive HA restart (retained MQTT) | partly – coordinator refetches on start; allowance is lost until next USSD run → consider `RestoreSensor` for allowance sensors |
| Login with password | yes, now optional (IK41 here has no password) |

- [ ] Decide on merge: current view is **don't merge**. Different delivery model (MQTT add-on vs
      native integration), different device/firmware family and cipher key. Instead: borrow ideas
      (SMS inbox attribute, restore-on-restart) and optionally support HH71 by making the cipher key
      / model check configurable — then link to their project in README as prior art.
- [ ] Check other JRD methods in the IK41 `sdk.js` worth exposing (e.g. `GetNetworkSettings`,
      connect/disconnect, roaming toggle as a switch).

## Small follow-ups
- [x] Modem unreachable (FRITZ!Box powers the stick only during failover) is a normal state
      (2026-11-30): no setup error, `Modem reachable` binary sensor, live entities unavailable,
      allowance kept and persisted in `.storage/tcl_linkkey.<entry>.allowance` across restarts.
- [x] README: offline behaviour documented; released v0.3.0 (2026-11-30).
- [ ] `sensor.…_modem_cycle_data_used` was created before it had a device class, so its registry
      unit stays bytes; change the display unit to GB in the entity settings (suggested unit only
      applies to new entities).
- [ ] Unit tests for `codes.py` (roaming inversion!) and `sensor._api_attributes` decoding.

## FRITZ!Box line-info integration (separate project, not part of tcl_linkkey)
- Data source: web UI `data.lua` pages via the `login_sid.lua` PBKDF2 login (reuse the logic in
  `/run/media/system/Data/Scripts/fritz`): `docOv` (cable overview: CMTS vendor, DOCSIS version,
  CM MAC, line state, frequency bands), `docInfo` (per-channel DS/US: frequency, modulation,
  power, MER/SNR, errors), `netMoni` (connections incl. LTE fallback, DynDNS, VPN, port releases).
  DSL boxes: `dslOv`/`dslStat` equivalents (attenuation, line length, INP, bitswap, profile, vector
  – the fields the old `mqtt_/fritzbox_extended.yaml.disabled` consumed).
- Old publisher FOUND: `/var/mnt/nas/projects/Python/fritzbox/stats.py`
  (github.com/Bluscream/fritzbox-extended-stats-mqtt). DSL only: polls `data.lua` `page=dslStat`
  every 10 s, publishes via ha-mqtt-discoverable. Reusable: field list + units (kbit/s, m, ms),
  `responses/data.json` = a real dslStat sample (`negotiatedValues[].{title,unit,val[].ds/us}`,
  `errorCounters`, `dataType: dsl`). Don't reuse: legacy MD5 login (use PBKDF2 v2), `lang=en`
  ignored because it matches German titles, busy loop (`continue` skips the sleep when nothing
  changed), DS/US merged into one value, hardcoded "Fritz!Box 7590" device.
- Detect `connectionType` (cable/dsl/fiber/lte) and only create the matching sensors.
- Request `lang=en` and map the German labels (`CMTS-Hersteller` → `cmts_vendor`, …) to stable keys.
- Gap vs core `fritz` integration (TR-064): no DOCSIS/DSL line details, no CMTS info, no channel
  table, no fallback-connection state. Prior art: only ad-hoc scrapers (simon42 forum thread).
- 2026-11-30 00:25: cable was down (`training`, no channels); box ran on LTE fallback via the IK41
  (external IP 192.168.51.130) → channel data could not be sampled yet.
