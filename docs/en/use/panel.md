# Panel and settings

> [← Docs](../../../README.md) · [🇨🇿 Česky](../../cs/use/panel.md)

The panel is a vanilla JavaScript ES module registered through `panel_custom`.
There is no build step and no Lovelace resource to add.

## Tabs

| Tab | Contents |
| --- | --- |
| **Control** | Live preview, multi-line compose box, colour flap buttons, start column, send order, speed, playlist builder, and saved playlists. |
| **Apps** | App cards with availability, a gear button for that app's settings, a mode button, and start/stop. |
| **Tuning** | Commands, Map, Auto-tune, Teach, and Drum sub-tabs. |
| **Settings** | Display, Apps, Drums, Simulation, and System sub-tabs. System nests Module OTA, Master OTA, and Connection & Backup. |

## Control

- Text is composed in the box, then sent with the selected **send order** and
  **speed**. The same wrapping rules as `send_text` apply, so what the preview
  shows is what the board receives.
- **Colour flap buttons** insert the firmware's lower-case colour characters
  (`r`, `o`, `y`, `g`, `b`, `p`, `w`). The drum has no colour emoji; the
  integration maps emoji to these flaps.
- **Start column** is 1-based and is applied before wrapping, like the `start`
  service field.
- **Playlists** are built page by page with their own delay and style, then
  saved under a name for `run_saved_playlist`.

## Apps

Each card shows the app name, description, icon, and availability. When an app
does not fit the layout, the card is disabled and states the requirement; see
[layout](../protocol/layout.md#app-availability). The gear button opens that
app's settings; the mode button picks a manifest-declared variant such as the
clock's `full`, `time`, `date`, or `minutes`. The `minutes` mode shows the
current two-digit minute of the hour and fits a 1 × 2 frame.

## Tuning

| Sub-tab | Purpose |
| --- | --- |
| **Commands** | Module list, online state, home, goto, relative steps, scan, sync, refresh. |
| **Map** | EEPROM position map per module, including clearing entries. |
| **Auto-tune** | Sweep a module through its drum and record positions. |
| **Teach** | Record the current position as a drum index, including index `0`. |
| **Drum** | Write a 64-character drum to the slave's EEPROM. The character map stays on the Map sub-tab. |

Moves are blocking. After `home`, `goto`, `step`, or `apply`, the master defers
its refresh by 5 seconds, so a module can briefly look offline; that is expected.

## Settings

### Display sub-tab

The Display sub-tab is one card with three sections: **Board Geometry**,
**Preferences** and **Developer Flags**. Geometry uses a compact three-column
grid, preferences a two-column grid, and the remaining developer options are
switch rows. **Save settings** sits in the sub-tab bar.

| Key | Meaning |
| --- | --- |
| `row_counts` | One comma-separated module count per physical row, for example `3,3,1`. Blank means automatic. |
| `rows`, `cols` | Frame dimensions. `0` derives them from the detected module count. |
| `debug_ignore_module_limit` | Debug switch: use the configured frame even when fewer modules are detected, and allow apps that normally need a larger board. Default `false`. |
| `debug_allow_incompatible_firmware` | Debug switch: allow flashing firmware whose bus or OTA generation does not match the master. Default `false`. |
| `ui_scale` | Preview scale in percent (`50`–`200`, default `100`). |
| `theme` | `auto` (follow Home Assistant), `light`, or `dark`. |
| `timezone` | IANA name such as `Europe/Prague`. Empty uses Home Assistant's timezone. |
| `units` | `auto`, `imperial`, or `metric`. |
| `page_delay` | Default page delay in seconds (`0.1`–`120`, default `5`). |

When debug mode is enabled, the status line shows a **DEBUG** badge. The panel
renders the whole configured canvas and app cards are enabled, but cells without
a physical module are skipped when commands are published. Turn it off again
before using the display normally. See
[debug override](../protocol/layout.md#debug-override).

### Simulation sub-tab

Module simulation has its own sub-tab with a single **Debug: simulate modules**
switch and a **Virtual modules** counter (`0`–`255`). Simulation runs only while
the switch is on and the counter is above `0`; the saved counter does nothing
while the switch is off. Turning either one off restores the real module state.

With simulation on, the status line shows a **SIM N** badge with the virtual
count. The panel previews that many modules even if the master is offline or
reports only two. Apps are checked against the simulated frame, so providers
that need 45–100 modules can be developed on a small bench setup. While
simulation is active, all MQTT commands are suppressed and scan, calibration and
firmware controls fail with a notice.

### Apps sub-tab

App settings are namespaced `<app>.<key>`, so two apps can both declare
`clock_format`. Defaults come from each `apps/<key>/manifest.json`. Legacy flat
keys from older releases are migrated on first load. A manifest field may use
`visible_when` to appear only when another field has a given value; the weather
API key field, for example, is hidden while a `weather` entity is selected.

The registered keys are `animations.*`, `clock.*`, `countdown.*`, `dashboard.*`,
`date.*`, `stocks.*`, and `weather.*`. See the app manifests for the exact list.

### Drums sub-tab

`default_drum` is the fallback 64-character drum used for modules that have not
reported their own. It is not a text field; the tab shows the drum and lets you
pick the stock one.

### System sub-tab

System has its own nested sub-tabs, defaulting to **Module OTA**:

| Nested sub-tab | Contents |
| --- | --- |
| **Module OTA** | Target module, published slave releases, local HEX upload, flash all, progress, and cancel. |
| **Master OTA** | Published master releases, local BIN upload, version/compatibility summary, progress, and cancel. |
| **Connection & Backup** | Connection and bus key/value tiles plus settings, playlist, and snapshot backup/restore. |

Only one nested page is rendered at a time, and progress stays local to its
sub-tab; there is no global OTA badge. The connection tiles show master state,
MQTT prefix, hardware and engine, with version and compatibility notes.

## Slave-module OTA

**Settings → System** also exposes the OTA controls. The primary selector lists
published Slave firmware releases from GitHub: stable tags first, then the
latest `dev` build. The panel downloads the selected HEX on demand, verifies its
manifest checksum and compatibility, validates the application region, and
streams it over `<prefix>/command/firmware`. A locally built `ATtiny1616_OTA`
`firmware.hex` remains available under **Local HEX (advanced)**. Progress arrives
in the `ota` status object, and the master blocks display traffic for roughly
20–25 seconds while flashing.

The same card also offers **FLASH ALL MODULES**. Flash-all walks the detected
modules in ascending id order. Modules restart into the application on their own
after a successful flash, so there is no boot button. Only one OTA session can
exist at a time, so the panel runs the queue strictly sequentially: the next
flash starts only after the previous module reports completion. A failed or
cancelled module stops the queue, and **Cancel** aborts the whole job. The
progress line shows the current module and completed count. The wire details are
in [slave OTA](../protocol/ota.md).

## Master OTA

**Settings → System → Master OTA** updates the ESP32 master itself over a
separate MQTT topic. The release picker lists published `master-app` builds,
stable first and then the latest `dev` build. Home Assistant downloads the
`.bin` only when you flash it, checks its SHA-256, and checks the release's
`mqtt_compat` against both this integration and the connected master. A known
mismatch blocks the flash; the debug switch is the only compatibility bypass.
Compatibility 3 also signs `begin` with the pairing secret from the integration
options and the master's current challenge.

After confirmation the master collects the image, verifies it, writes it to the
inactive OTA partition, reboots, and publishes its new version. The panel
considers the update successful only after that reconnect, within five minutes.
Cancel is available while collecting; after `flash` the master reboots on its
own and there is no reset button. If it does not come back, check TLS and
pairing, then reflash over USB: ArduinoOTA has been removed. See the
[protocol contract](../protocol/master-ota.md).

**Local BIN (advanced)** accepts a locally built app-only `firmware.bin`. An
expected version is optional; without it the panel warns and only confirms the
reconnect. With an expected version, a mismatch with either MQTT generation is
refused; without one, the compatibility check is skipped and only the warning
is shown. Slave OTA and master OTA cannot run at the same time.

## Behaviour notes

- Static inputs are not re-rendered while focused, so typing is not interrupted
  by status updates.
- The selected tab, settings sub-tab, nested System sub-tab, and preview scale
  persist in `localStorage`; they are per-browser, not per-installation.
- Language switching covers panel strings, settings labels, app manifests, and
  service/entity names.

## See also

- [Entities](../use/entities.md)
- [Services](../use/services.md)
- [Master OTA protocol](../protocol/master-ota.md)
- [YAML examples](../automation/examples.md)
