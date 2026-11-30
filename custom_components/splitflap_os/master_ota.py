"""Pure helpers for the ESP32 master self-update channel.

The master flashes its own application image over MQTT, independently of the
slave-module OTA chain in :mod:`ota`. This module has no Home Assistant imports
so the normalization and validation can be tested under plain Python.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from typing import Any, Final

# States published by the master in the "master_ota" status object.
MASTER_OTA_STATE_IDLE: Final = "idle"
MASTER_OTA_STATE_COLLECTING: Final = "collecting"
MASTER_OTA_STATE_APPLYING: Final = "applying"
MASTER_OTA_STATE_REBOOTING: Final = "rebooting"
MASTER_OTA_STATE_DONE: Final = "done"
MASTER_OTA_STATE_FAILED: Final = "failed"
MASTER_OTA_STATE_CANCELLED: Final = "cancelled"

MASTER_OTA_STATES: Final = frozenset(
    {
        MASTER_OTA_STATE_IDLE,
        MASTER_OTA_STATE_COLLECTING,
        MASTER_OTA_STATE_APPLYING,
        MASTER_OTA_STATE_REBOOTING,
        MASTER_OTA_STATE_DONE,
        MASTER_OTA_STATE_FAILED,
        MASTER_OTA_STATE_CANCELLED,
    }
)

#: States in which a second firmware operation must be refused.
MASTER_OTA_STATES_ACTIVE: Final = frozenset(
    {
        MASTER_OTA_STATE_COLLECTING,
        MASTER_OTA_STATE_APPLYING,
        MASTER_OTA_STATE_REBOOTING,
    }
)

# Actions accepted on <prefix>/command/master_firmware. After "flash" the
# master reboots automatically; there is deliberately no "reset" action.
MASTER_FIRMWARE_ACTION_BEGIN: Final = "begin"
MASTER_FIRMWARE_ACTION_CHUNK: Final = "chunk"
MASTER_FIRMWARE_ACTION_FLASH: Final = "flash"
MASTER_FIRMWARE_ACTION_CANCEL: Final = "cancel"

#: Upper bound for an app-only ESP32 image. The master uses two 1.875 MiB app
#: slots (min_spiffs.csv), so this is the largest image Home Assistant will
#: ship. The published mqtt-compat-3 image is 1,477,664 bytes and must fit.
MASTER_OTA_MAX_SIZE: Final = 0x1E0000  # 1,966,080 bytes (one app slot)

#: Image bytes per chunk (10,920 base64 characters). The master reserves a
#: 24,576-byte MQTT buffer; 768-byte chunks needed ~1,900 back-to-back QoS-0
#: messages for one release and the broker dropped the tail of the burst.
#: The value must be a multiple of 3: the master carries incomplete base64
#: groups between chunks, so padding in a non-final chunk corrupts the stream.
MASTER_OTA_CHUNK_BYTES: Final = 8190

#: Yield between chunks. QoS 0 gives the publisher no backpressure, and the
#: master writes each chunk into flash inside its MQTT callback, so a short
#: pause keeps the broker's queue for the single subscriber shallow.
MASTER_OTA_CHUNK_PAUSE_SECONDS: Final = 0.02

#: How long the panel waits for the master to reconnect after a flash.
MASTER_OTA_REBOOT_TIMEOUT_SECONDS: Final = 300

_MASTER_VERSION_PATTERN = re.compile(r"^\d+\.(\d+)\.\d+\.\d+$")
_CHALLENGE_PATTERN = re.compile(r"^[0-9a-f]{32}$")
_KEY_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_DIGEST_PATTERN = re.compile(r"^[0-9a-f]{64}$")

#: Domain separator fixed by the master's OtaAuthorization contract. Never
#: derive this from JSON key order or payload formatting.
MASTER_OTA_AUTH_PREFIX: Final = "sf-master-ota-v3"


def master_mqtt_from_version(version: Any) -> int | None:
    """Return the MQTT compat generation from ``<bus>.<mqtt>.<release>``."""

    if not isinstance(version, str):
        return None
    match = _MASTER_VERSION_PATTERN.match(version.strip())
    return int(match.group(1)) if match else None


def clean_master_ota_key(value: Any) -> str:
    """Normalize a pairing secret to 64 lowercase hex characters.

    An empty value means "not configured" (master OTA simply cannot be used).
    A malformed value is rejected rather than silently truncated, because the
    master would reject the HMAC anyway.
    """

    cleaned = str(value or "").strip().lower()
    if not cleaned:
        return ""
    if not _KEY_PATTERN.fullmatch(cleaned):
        raise ValueError("invalid_master_ota_key")
    return cleaned


def master_ota_auth_message(
    challenge: str, version: str, size: int, sha256: str
) -> str:
    """Return the exact canonical bytes covered by the pairing HMAC."""

    return (
        f"{MASTER_OTA_AUTH_PREFIX}\n"
        f"{challenge}\n"
        f"{version}\n"
        f"{int(size)}\n"
        f"{sha256}"
    )


def master_ota_auth(
    *,
    pairing_secret: str,
    challenge: str,
    version: str,
    size: int,
    sha256: str,
) -> str:
    """Sign a master ``begin`` command; raises a stable error code if invalid.

    This module is Home Assistant free so the signature can be checked against
    the master's published test vector without a running server.
    """

    key_text = clean_master_ota_key(pairing_secret)
    if not key_text:
        raise ValueError("master_ota_pairing_missing")
    if not isinstance(challenge, str) or not _CHALLENGE_PATTERN.fullmatch(challenge):
        raise ValueError("master_ota_challenge_missing")
    if not isinstance(version, str) or not _MASTER_VERSION_PATTERN.fullmatch(version):
        raise ValueError("master_release_version_invalid")
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise ValueError("master_ota_size_invalid")
    if not isinstance(sha256, str) or not _DIGEST_PATTERN.fullmatch(sha256):
        raise ValueError("master_firmware_checksum_mismatch")

    message = master_ota_auth_message(challenge, version, size, sha256)
    digest = hmac.new(
        bytes.fromhex(key_text), message.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return digest


def master_ota_challenge(status: Any) -> str:
    """Return a usable challenge from normalized master OTA status.

    ``paired`` is a strict additive status flag. A missing/non-boolean value is
    treated as corrupt status and refuses the flash; a legitimate ``False``
    means the key has not been used yet, so the first signed ``begin`` is still
    allowed to pair the master.
    """

    if not isinstance(status, dict):
        raise ValueError("master_ota_challenge_missing")
    paired = status.get("paired")
    if not isinstance(paired, bool):
        raise ValueError("master_ota_paired_invalid")
    challenge = status.get("challenge")
    if not isinstance(challenge, str) or not _CHALLENGE_PATTERN.fullmatch(challenge):
        raise ValueError("master_ota_challenge_missing")
    return challenge


def normalize_master_ota(raw: Any) -> dict[str, Any]:
    """Normalize one ``master_ota`` status object.

    The canonical object always carries every field: an absent value is
    ``None`` for versions/errors and ``0`` for counters. An unknown state
    falls back to ``idle`` rather than being trusted by the panel.
    """

    result: dict[str, Any] = {
        "state": MASTER_OTA_STATE_IDLE,
        "progress": 0,
        "received": 0,
        "size": 0,
        "version": None,
        "target_version": None,
        "error": None,
        "challenge": None,
        "paired": False,
    }
    if not isinstance(raw, dict):
        return result

    state = str(raw.get("state") or MASTER_OTA_STATE_IDLE).strip().lower()
    result["state"] = state if state in MASTER_OTA_STATES else MASTER_OTA_STATE_IDLE

    progress = raw.get("progress")
    if isinstance(progress, int) and not isinstance(progress, bool):
        result["progress"] = max(0, min(100, progress))
    for field in ("received", "size"):
        value = raw.get(field)
        if isinstance(value, int) and not isinstance(value, bool):
            result[field] = max(0, value)
    for field in ("version", "target_version", "error"):
        value = raw.get(field)
        if isinstance(value, str) and value.strip():
            result[field] = value.strip()

    challenge = raw.get("challenge")
    if isinstance(challenge, str) and _CHALLENGE_PATTERN.fullmatch(challenge.strip()):
        result["challenge"] = challenge.strip()
    paired = raw.get("paired")
    if isinstance(paired, bool):
        result["paired"] = paired

    return result


def empty_master_ota() -> dict[str, Any]:
    """The always-present idle object used until the first status payload."""

    return normalize_master_ota(None)
