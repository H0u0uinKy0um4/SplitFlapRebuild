# Master OTA

> [← Docs](../../../README.md) · [🇨🇿 Česky](../../cs/protocol/master-ota.md)

The panel can update the ESP32 master itself. This is a separate channel from
[slave OTA](ota.md): the master flashes its own application over MQTT, while
module updates travel over the RS485 bootloader. Home Assistant never speaks
RS485. Master updates are authenticated and the transport is TLS.

Master self-update requires master firmware with `mqtt_compat` 3 (for example
`1.3.0.0`) and this integration's `MQTT_COMPAT` 3 (`3.0.1`). Older masters keep
handling display and slave OTA normally; the Master OTA card still appears but
flashing is blocked.

## Requirements

- Configure the broker, the master and Home Assistant's MQTT integration for
  certificate-verified TLS on port **8883**. The master requires a broker CA in
  `MQTT_CA_CERT` and an `MQTT_HOST` matching the certificate CN/SAN. A missing
  CA makes the master fail closed; it never calls `setInsecure()` and does not
  silently fall back to plaintext. `SPLFLAP_MQTT_TLS=0` is a visible, explicit
  opt-out for isolated labs only. This integration has no separate TLS switch:
  it publishes through the Home Assistant MQTT integration, which must be
  connected to the same TLS broker.
- Read the pairing secret from the master's **hardware USB serial port** and
  store it in the integration's configuration or options. Master flashing is
  unavailable while it is empty.

## Pairing and authorization

On first boot the master generates 32 random bytes in NVS and prints them as 64
hexadecimal characters on hardware USB serial only. The secret is never
published to MQTT, sent through the web console, stored in snapshots or backups,
or shown in the panel. Send `!pair` on hardware USB serial to rotate it; update
the integration options afterwards.

The master publishes a random 32-hex-character `master_ota.challenge` and an
additive `master_ota.paired` flag in its status payload. `paired: false` is a
normal first-boot state: the first accepted `begin` performs the pairing and
sets it to `true`. Home Assistant requires a strict boolean `paired` value and a
valid lowercase-hex challenge before it will sign anything.

A `begin` command carries `challenge` and `auth` in addition to `version`,
`size` and `sha256`. `auth` is lowercase-hex

```text
HMAC-SHA256(key, "sf-master-ota-v3\n" + challenge + "\n" + version +
            "\n" + size + "\n" + sha256)
```

where `key` is the 32 raw bytes decoded from the 64-hex pairing secret. Home
Assistant computes it from the exact fields sent in the command and the latest
**online** challenge. Missing key, stale or malformed challenge, malformed
status, bad version or a checksum mismatch fail locally before any command is
published. The master compares in constant time and rejects a wrong key or a
replayed challenge before reserving an OTA slot.

## Safety model

- Only **app-only ESP32 `.bin` images** are accepted. The master writes them to
  one of two OTA partitions and rolls back automatically if the new image does
  not boot successfully.
- Home Assistant verifies SHA-256 before publishing any chunk. The master
  verifies the staged image and only commits it after the verified boot. The
  anti-rollback floor is raised after a verified commit, so an older image is
  refused afterwards.
- Only one firmware operation may own the master. A running
  [slave OTA](ota.md#session-behaviour) session blocks a master flash and vice
  versa.
- Success is not "commands were sent": it means the master reconnected within
  **five minutes** with the expected version. A local upload without an
  expected version is allowed, but warns and only confirms the reconnect.
- The panel asks for confirmation before applying an image. **Cancel** is only
  available while the master is collecting; once `flash` is sent the master
  reboots automatically and there is deliberately no `reset` action on this
  topic.
- ArduinoOTA has been removed from master firmware. There is no network
  recovery port; see [recovery](#recovery).

## Commands

Published to `<prefix>/command/master_firmware` as JSON (not retained):

| Action | Payload | Notes |
| --- | --- | --- |
| `begin` | `{"action": "begin", "version": "1.3.0.0", "sha256": "<64 hex>", "size": 524288, "challenge": "<32 hex>", "auth": "<64 hex>"}` | Start collecting an image. All fields are required in compatibility 3; an empty `version` is rejected. |
| `chunk` | `{"action": "chunk", "data": "<base64>"}` | Append raw image bytes. Home Assistant sends 8190 image bytes per chunk (10,920 base64 characters), paced by 20 ms so the broker does not drop QoS-0 messages. Each non-final chunk is a multiple of three bytes so the master's incremental base64 decoder stays aligned. |
| `flash` | `{"action": "flash"}` | Verify and apply the staged image; the master reboots automatically. |
| `cancel` | `{"action": "cancel"}` | Discard a staged image. Accepted only while collecting. |

There is no `reset` action. Home Assistant accepts an app-only image up to
**1.875 MiB** (1,966,080 bytes, one master OTA slot) and drops an image whose
checksum does not match. The published `mqtt-compat-3` image is 1,477,664 bytes,
so it fits comfortably.

## Status object

The master publishes `master_ota` inside `<prefix>/status`, next to the
unchanged slave `ota` object:

```json
{
  "version": "1.3.0.0",
  "bus_compat": 1,
  "mqtt_compat": 3,
  "ip": "10.0.1.42",
  "ota": {"state": "idle"},
  "master_ota": {
    "state": "collecting",
    "progress": 40,
    "received": 2048,
    "size": 5120,
    "version": "1.3.0.0",
    "target_version": "1.3.1.0",
    "error": null,
    "challenge": "0123456789abcdef0123456789abcdef",
    "paired": true
  }
}
```

| Field | Type | Meaning |
| --- | --- | --- |
| `state` | string | `idle`, `collecting`, `applying`, `rebooting`, `done`, `failed`, or `cancelled`. |
| `progress` | int | 0–100 while collecting/applying. |
| `received` | int | Image bytes collected so far. |
| `size` | int | Expected image size in bytes. |
| `version` | string | Version currently booted on the master. |
| `target_version` | string | Version of the staged image, when known. |
| `error` | string | Present when the session failed, including master authorization refusals. |
| `challenge` | string | Current 32-hex character authorization challenge, or `null` when absent/malformed. |
| `paired` | bool | `true` after an accepted `begin`; `false` is valid on first boot. Non-boolean values are invalid. |

Unknown states fall back to `idle`. Offline or retained payloads never replace
the last online OTA state, so a stale challenge cannot be used to sign a flash.
`ip` is diagnostic data only; the panel does not connect to it. See
[overview](overview.md#status-payload) for the rest of the status payload.

## Published releases

The master repository publishes `firmware.bin` plus a generated `firmware.json`
manifest to GitHub Releases. Pushes update a rolling `dev` release; tags create
immutable stable releases. A master manifest looks like:

```json
{
  "schema": 1,
  "kind": "master-app",
  "channel": "stable",
  "version": "1.3.0.0",
  "mqtt_compat": 3,
  "bus_compat": 1,
  "image": "firmware.bin",
  "sha256": "<64 hex>",
  "notes": "paired master OTA over TLS"
}
```

`kind: "master-app"` keeps it out of the slave release list, which uses
`slave-app` and a `.hex` asset. `bus_compat` is diagnostic here: the master's
RS485 generation is checked for slave flashes, not for its own update.

Before allowing a master flash, Home Assistant compares the release's
`mqtt_compat` with **both** its own `MQTT_COMPAT` and the connected master's
reported `mqtt_compat` (falling back to the older `compat` alias). A known
mismatch is blocked; an unknown master generation warns; the
`Debug: allow incompatible firmware` setting can downgrade a known mismatch to
a warning for development. Publishing a release alone never bypasses the gate.

## Panel surface

The controls live in **Settings → System → Master OTA**. The pairing secret is
entered in the integration's configuration/options, not in the panel, and is
never displayed there. Master rejection text is translated into stable panel
keys such as a stale challenge or failed authorization. The release picker lists
published master builds, stable first, then the latest `dev` build; HASC
downloads the `.bin` only when a release is flashed and verifies its checksum.
**Local BIN (advanced)** accepts a locally built app-only `firmware.bin` with an
expected version. Progress and the reconnect countdown stay inside this
sub-tab; there is no global badge. See the [panel guide](../use/panel.md#master-ota).

This is panel-only in v1: there is no Home Assistant automation service. The
WebSocket commands are `splitflap_os/list_master_firmware_releases`,
`splitflap_os/flash_master_firmware_release`, `splitflap_os/flash_master_firmware`,
and `splitflap_os/cancel_master_firmware`.

## Recovery

ArduinoOTA and the web console are not firmware update paths. A bad image rolls
back to the previous partition automatically. If the master still does not
answer MQTT after five minutes, verify the TLS connection, prefix, pairing
secret and current challenge, then reflash the master over **USB**. The
retained `ip` field remains diagnostic only.

## See also

- [Slave OTA](ota.md)
- [Commands](commands.md)
- [Protocol overview](overview.md)
- [Versioning](versioning.md)
- [Panel and settings](../use/panel.md)
- [Troubleshooting](../automation/troubleshooting.md)
