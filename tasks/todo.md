# TCL LinkKey IK41 – open tasks

## Next up
- [ ] **Publish as a repo**: create the GitHub repository (`Bluscream/tcl-linkkey-hass`, matches
      `manifest.json` documentation URL), `git init`, first commit, push.
- [ ] **Marketplace (ex-HACS) install instructions** in README: custom-repository steps plus a
      `my.home-assistant.io` "open repository" link/badge (and optionally a QR code of that link).
      `hacs.json` already exists — verify fields.
- [ ] **Branding**: icon / logo / banner (`icon.png`, `logo.png` 256×256 + `@2x`) in the repo; for
      HA's integration page brand images go via `home-assistant/brands` or the newer in-repo
      `brand/` folder — check which the current HA (2026.11) uses for custom integrations.
- [ ] GitHub workflows: only `workflow_dispatch` active; automatic triggers commented out with the
      "workflows do not run under this account" note.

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
- [ ] `sensor.…_modem_cycle_data_used` was created before it had a device class, so its registry
      unit stays bytes; change the display unit to GB in the entity settings (suggested unit only
      applies to new entities).
- [ ] Unit tests for `codes.py` (roaming inversion!) and `sensor._api_attributes` decoding.
