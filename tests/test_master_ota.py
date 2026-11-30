"""Host tests for the master self-update status contract.

Run with ``python3 tests/test_master_ota.py``. The helpers are Home Assistant
free, so the published status shape can be checked without a running server.
"""

from __future__ import annotations

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
COMPONENT_DIR = os.path.join(os.path.dirname(HERE), "custom_components", "splitflap_os")
sys.path.insert(0, COMPONENT_DIR)

import master_ota  # noqa: E402  (path is prepared above)


class VersionTests(unittest.TestCase):
    def test_master_version_carries_mqtt_generation(self) -> None:
        """Master versions are <bus>.<mqtt>.<release>, unlike slave versions."""

        self.assertEqual(master_ota.master_mqtt_from_version("1.3.0.0"), 3)
        # Legacy generations are still parsed so old status payloads remain
        # readable, even though flashing is gated to compat 3 now.
        self.assertEqual(master_ota.master_mqtt_from_version("1.2.0.0"), 2)
        self.assertEqual(master_ota.master_mqtt_from_version(" 1.11.3.4 "), 11)
        self.assertIsNone(master_ota.master_mqtt_from_version("1.0.1"))
        self.assertIsNone(master_ota.master_mqtt_from_version("v2.0.0"))
        self.assertIsNone(master_ota.master_mqtt_from_version(None))


class NormalizeTests(unittest.TestCase):
    def test_empty_status_is_always_present(self) -> None:
        self.assertEqual(
            master_ota.empty_master_ota(),
            {
                "state": "idle",
                "progress": 0,
                "received": 0,
                "size": 0,
                "version": None,
                "target_version": None,
                "error": None,
                "challenge": None,
                "paired": False,
            },
        )

    def test_normalize_keeps_known_state_and_clamps_counters(self) -> None:
        normalized = master_ota.normalize_master_ota(
            {
                "state": "COLLECTING",
                "progress": 140,
                "received": 512,
                "size": 1024,
                "version": "1.3.0.0",
                "target_version": "1.3.1.0",
                "error": "  ",
                "challenge": "0123456789abcdef0123456789abcdef",
                "paired": True,
                "extra": "ignored",
            }
        )
        self.assertEqual(normalized["state"], "collecting")
        self.assertEqual(normalized["progress"], 100)
        self.assertEqual(normalized["received"], 512)
        self.assertEqual(normalized["size"], 1024)
        self.assertEqual(normalized["version"], "1.3.0.0")
        self.assertEqual(normalized["target_version"], "1.3.1.0")
        self.assertIsNone(normalized["error"])
        self.assertEqual(
            normalized["challenge"], "0123456789abcdef0123456789abcdef"
        )
        self.assertIs(normalized["paired"], True)
        self.assertNotIn("extra", normalized)

    def test_challenge_is_strict_and_paired_is_strict_bool(self) -> None:
        normalized = master_ota.normalize_master_ota(
            {
                "challenge": "0123456789ABCDEF0123456789ABCDEF",
                "paired": "true",
            }
        )
        self.assertIsNone(normalized["challenge"])
        self.assertIs(normalized["paired"], False)

        short = master_ota.normalize_master_ota(
            {"challenge": "abc", "paired": 1}
        )
        self.assertIsNone(short["challenge"])
        self.assertIs(short["paired"], False)

    def test_unknown_state_falls_back_to_idle(self) -> None:
        normalized = master_ota.normalize_master_ota(
            {"state": "unknown", "progress": -5, "received": -1}
        )
        self.assertEqual(normalized["state"], "idle")
        self.assertEqual(normalized["progress"], 0)
        self.assertEqual(normalized["received"], 0)

    def test_active_states_cover_the_whole_session(self) -> None:
        self.assertEqual(
            set(master_ota.MASTER_OTA_STATES_ACTIVE),
            {"collecting", "applying", "rebooting"},
        )
        self.assertNotIn("done", master_ota.MASTER_OTA_STATES_ACTIVE)
        self.assertNotIn("failed", master_ota.MASTER_OTA_STATES_ACTIVE)


class AuthorizationTests(unittest.TestCase):
    # The master prints 32 raw bytes as 64 hex characters on USB serial.
    KEY = b"0123456789abcdef0123456789abcdef".hex()
    CHALLENGE = "0123456789abcdef0123456789abcdef"

    def test_published_fixed_vector(self) -> None:
        """The master's OtaAuthorization vector must match byte for byte."""

        self.assertEqual(
            master_ota.master_ota_auth_message(
                self.CHALLENGE, "1.3.0.0", 1234, "0" * 64
            ),
            f"sf-master-ota-v3\n{self.CHALLENGE}\n1.3.0.0\n1234\n{'0' * 64}",
        )
        self.assertEqual(
            master_ota.master_ota_auth(
                pairing_secret=self.KEY,
                challenge=self.CHALLENGE,
                version="1.3.0.0",
                size=1234,
                sha256="0" * 64,
            ),
            "d96c08e0b0a76e54fe626db04e7527d879a0142249ed4025c18eaa6f8514208f",
        )

    def test_pairing_secret_is_normalized_but_never_guessed(self) -> None:
        self.assertEqual(master_ota.clean_master_ota_key(f"  {self.KEY.upper()} "), self.KEY)
        self.assertEqual(master_ota.clean_master_ota_key(""), "")
        self.assertEqual(master_ota.clean_master_ota_key(None), "")
        for bad in ("abc", self.KEY[:-2], self.KEY + "00", "g" * 64):
            with self.assertRaises(ValueError) as ctx:
                master_ota.clean_master_ota_key(bad)
            self.assertEqual(str(ctx.exception), "invalid_master_ota_key")

    def test_signing_fails_closed_on_bad_inputs(self) -> None:
        good = {
            "pairing_secret": self.KEY,
            "challenge": self.CHALLENGE,
            "version": "1.3.0.0",
            "size": 1234,
            "sha256": "0" * 64,
        }
        for field, value, code in (
            ("pairing_secret", "", "master_ota_pairing_missing"),
            ("challenge", "bad", "master_ota_challenge_missing"),
            ("version", "", "master_release_version_invalid"),
            ("size", 0, "master_ota_size_invalid"),
            ("sha256", "00", "master_firmware_checksum_mismatch"),
        ):
            args = {**good, field: value}
            with self.assertRaises(ValueError) as ctx:
                master_ota.master_ota_auth(**args)
            self.assertEqual(str(ctx.exception), code)

    def test_status_challenge_requires_a_boolean_pairing_flag(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            master_ota.master_ota_challenge({"challenge": self.CHALLENGE})
        self.assertEqual(str(ctx.exception), "master_ota_paired_invalid")

        # False is a valid first-boot state: the signed begin performs pairing.
        self.assertEqual(
            master_ota.master_ota_challenge(
                {"challenge": self.CHALLENGE, "paired": False}
            ),
            self.CHALLENGE,
        )


class ContractTests(unittest.TestCase):
    def test_transport_limits_are_stable(self) -> None:
        self.assertEqual(master_ota.MASTER_OTA_CHUNK_BYTES, 8190)
        # The master keeps partial base64 groups between chunks: a non-final
        # chunk with padding would shift every following byte.
        self.assertEqual(master_ota.MASTER_OTA_CHUNK_BYTES % 3, 0)
        self.assertEqual(master_ota.MASTER_OTA_CHUNK_PAUSE_SECONDS, 0.02)
        self.assertEqual(master_ota.MASTER_OTA_MAX_SIZE, 0x1E0000)
        # The published mqtt-compat-3 master image must fit in one app slot.
        self.assertGreater(master_ota.MASTER_OTA_MAX_SIZE, 1_477_664)
        self.assertEqual(master_ota.MASTER_OTA_REBOOT_TIMEOUT_SECONDS, 300)

    def test_actions_match_the_master_topic(self) -> None:
        self.assertEqual(
            [
                master_ota.MASTER_FIRMWARE_ACTION_BEGIN,
                master_ota.MASTER_FIRMWARE_ACTION_CHUNK,
                master_ota.MASTER_FIRMWARE_ACTION_FLASH,
                master_ota.MASTER_FIRMWARE_ACTION_CANCEL,
            ],
            ["begin", "chunk", "flash", "cancel"],
        )


if __name__ == "__main__":
    unittest.main()
