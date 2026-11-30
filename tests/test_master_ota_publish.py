"""Host test for the master firmware publish stream.

Run with ``python3 tests/test_master_ota_publish.py``. Home Assistant is not
installed, so the MQTT transport is stubbed. The probe drives the real
``async_flash_master_image`` loop with the published image size and asserts
that the chunk stream stays small enough for the master's MQTT receive buffer
and the broker's per-client queue.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
import types
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
COMPONENT_DIR = HERE.parent / "custom_components" / "splitflap_os"
sys.path.insert(0, str(COMPONENT_DIR))

PUBLISHED: list[tuple[str, str]] = []


async def fake_publish(hass, topic: str, payload: str) -> None:
    PUBLISHED.append((topic, payload))


def stub(name: str, **attrs) -> types.ModuleType:
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    sys.modules[name] = module
    return module


stub("homeassistant")
stub("homeassistant.components")
stub("homeassistant.components.mqtt", async_publish=fake_publish)
stub("homeassistant.config_entries", ConfigEntry=dict)
stub(
    "homeassistant.core",
    CALLBACK_TYPE=object,
    HomeAssistant=object,
    callback=lambda fn: fn,
)
stub("homeassistant.helpers")
stub("homeassistant.helpers.device_registry", DeviceInfo=dict)
stub("homeassistant.helpers.dispatcher", async_dispatcher_send=lambda *a: None)
stub("homeassistant.helpers.event", async_call_later=lambda *a, **k: None)
stub("homeassistant.helpers.storage", Store=object)
stub("homeassistant.util")
stub("homeassistant.util.dt")
stub(
    "homeassistant.const",
    Platform=types.SimpleNamespace(
        SENSOR="sensor", BUTTON="button", TEXT="text", SELECT="select"
    ),
)

package = types.ModuleType("splitflap_os_stub")
package.__path__ = [str(COMPONENT_DIR)]
sys.modules[package.__name__] = package

from splitflap_os_stub import coordinator as coordinator_module  # noqa: E402
from splitflap_os_stub.const import CONF_MASTER_OTA_KEY  # noqa: E402
from splitflap_os_stub.coordinator import SplitFlapCoordinator  # noqa: E402
from splitflap_os_stub.master_ota import (  # noqa: E402
    MASTER_OTA_CHUNK_BYTES,
    MASTER_OTA_CHUNK_PAUSE_SECONDS,
    MASTER_OTA_MAX_SIZE,
    master_ota_auth,
)

# The master setBufferSize(24576) in its MQTT adapter; a chunk command must
# leave room for the fixed header, topic and JSON envelope.
MASTER_MQTT_BUFFER_BYTES = 24576
# Published mqtt-compat-3 firmware.bin.
PUBLISHED_IMAGE_BYTES = 1_477_664
# 32 random bytes printed as hex on the master's hardware USB serial port.
PAIRING_KEY = b"0123456789abcdef0123456789abcdef".hex()
CHALLENGE = "0123456789abcdef0123456789abcdef"


def make_coordinator(key: str | None, master_ota: dict) -> SplitFlapCoordinator:
    """Build the smallest coordinator double crossing the real publish seam."""

    coordinator = object.__new__(SplitFlapCoordinator)
    coordinator.hass = types.SimpleNamespace()
    coordinator.prefix = "splitflap"
    coordinator.data = {"status": "online"}
    coordinator.entry = types.SimpleNamespace(
        data={},
        options={CONF_MASTER_OTA_KEY: key} if key is not None else {},
    )
    coordinator.status = types.SimpleNamespace(
        ota={"state": "idle"}, master_ota=master_ota
    )
    return coordinator


class MasterPublishTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        # Keep the probe fast; the real pacing is pinned in test_master_ota.py.
        self._pause = coordinator_module.MASTER_OTA_CHUNK_PAUSE_SECONDS
        coordinator_module.MASTER_OTA_CHUNK_PAUSE_SECONDS = 0.0

    def tearDown(self) -> None:
        coordinator_module.MASTER_OTA_CHUNK_PAUSE_SECONDS = self._pause

    async def test_full_image_uses_a_bounded_chunk_stream(self) -> None:
        PUBLISHED.clear()
        image = bytes((i * 7 + 3) & 0xFF for i in range(PUBLISHED_IMAGE_BYTES))
        digest = hashlib.sha256(image).hexdigest()
        version = "1.3.0.0"
        coordinator = make_coordinator(
            PAIRING_KEY,
            {"state": "idle", "challenge": CHALLENGE, "paired": False},
        )

        with self.assertLogs(coordinator_module._LOGGER, level="DEBUG") as logs:
            result = await coordinator.async_flash_master_image(
                image, version=version
            )
        chunks = [payload for _, payload in PUBLISHED if '"action": "chunk"' in payload]
        begins = [payload for _, payload in PUBLISHED if '"action": "begin"' in payload]
        flashes = [payload for _, payload in PUBLISHED if '"action": "flash"' in payload]

        encoded_chunks = [json.loads(payload)["data"] for payload in chunks]
        begin = json.loads(begins[0]) if begins else {}
        expected_auth = master_ota_auth(
            pairing_secret=PAIRING_KEY,
            challenge=CHALLENGE,
            version=version,
            size=PUBLISHED_IMAGE_BYTES,
            sha256=digest,
        )

        self.assertEqual(len(begins), 1)
        self.assertEqual(len(flashes), 1)
        self.assertEqual(
            begin,
            {
                "action": "begin",
                "version": version,
                "sha256": digest,
                "size": PUBLISHED_IMAGE_BYTES,
                "challenge": CHALLENGE,
                "auth": expected_auth,
            },
        )
        # The pairing secret and its derived credential never reach a log line.
        joined = "\n".join(logs.output)
        self.assertNotIn(PAIRING_KEY, joined)
        self.assertNotIn(expected_auth, joined)
        self.assertIn("'auth': '<redacted>'", joined)
        # Padding in a non-final chunk shifts the master's carried base64 bits.
        self.assertTrue(all("=" not in data for data in encoded_chunks[:-1]))
        self.assertEqual(len(encoded_chunks[0]), 10_920)
        self.assertEqual(result["chunks"], len(chunks))
        self.assertEqual(result["sha256"], digest)
        self.assertEqual(len(image), PUBLISHED_IMAGE_BYTES)
        self.assertLessEqual(len(image), MASTER_OTA_MAX_SIZE)
        self.assertGreater(MASTER_OTA_CHUNK_PAUSE_SECONDS, 0)

        # 768-byte chunks produced 1,925 QoS-0 messages and the broker dropped
        # the tail; the stream must stay far below a broker client queue.
        self.assertLessEqual(len(chunks), 256, "too many tiny chunk messages")
        self.assertEqual(
            len(chunks),
            (PUBLISHED_IMAGE_BYTES + MASTER_OTA_CHUNK_BYTES - 1)
            // MASTER_OTA_CHUNK_BYTES,
        )
        self.assertLess(
            max(len(payload) for payload in chunks),
            MASTER_MQTT_BUFFER_BYTES,
            "chunk payload does not fit the master's MQTT buffer",
        )

    async def test_signing_uses_the_published_challenge_and_exact_fields(self) -> None:
        PUBLISHED.clear()
        image = b"master firmware image"
        digest = hashlib.sha256(image).hexdigest()
        coordinator = make_coordinator(
            f"  {PAIRING_KEY.upper()}  ",
            {"state": "idle", "challenge": CHALLENGE, "paired": True},
        )

        await coordinator.async_flash_master_image(
            image, version=" 1.3.0.0 ", sha256=digest.upper()
        )
        begin = json.loads(next(payload for _, payload in PUBLISHED if '"action": "begin"' in payload))

        self.assertEqual(begin["challenge"], CHALLENGE)
        self.assertEqual(begin["version"], "1.3.0.0")
        self.assertEqual(begin["size"], len(image))
        self.assertEqual(begin["sha256"], digest)
        self.assertEqual(
            begin["auth"],
            master_ota_auth(
                pairing_secret=PAIRING_KEY,
                challenge=CHALLENGE,
                version="1.3.0.0",
                size=len(image),
                sha256=digest,
            ),
        )

    async def test_unsafe_inputs_fail_before_publishing(self) -> None:
        cases = (
            (None, {"state": "idle", "challenge": CHALLENGE, "paired": False},
             "1.3.0.0", "master_ota_pairing_missing"),
            ("abc", {"state": "idle", "challenge": CHALLENGE, "paired": False},
             "1.3.0.0", "invalid_master_ota_key"),
            (PAIRING_KEY, {"state": "idle", "challenge": None, "paired": False},
             "1.3.0.0", "master_ota_challenge_missing"),
            (PAIRING_KEY, {"state": "idle", "challenge": CHALLENGE, "paired": "false"},
             "1.3.0.0", "master_ota_paired_invalid"),
            (PAIRING_KEY, {"state": "idle", "challenge": CHALLENGE, "paired": False},
             "", "master_release_version_invalid"),
        )
        for key, master_ota, version, code in cases:
            with self.subTest(code=code):
                PUBLISHED.clear()
                coordinator = make_coordinator(key, master_ota)
                with self.assertRaises(ValueError) as ctx:
                    await coordinator.async_flash_master_image(
                        b"image", version=version
                    )
                self.assertEqual(str(ctx.exception), code)
                self.assertEqual(PUBLISHED, [], "a rejected begin published commands")


if __name__ == "__main__":
    unittest.main(verbosity=2)
