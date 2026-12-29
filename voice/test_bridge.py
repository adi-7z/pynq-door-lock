"""Unit tests for UART bridge protocol and live profile PIN encryption/changes (no models/hardware required)."""
from contextlib import closing
import sqlite3
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from pathlib import Path

import numpy as np

# Allow running without optional runtime packages installed in minimal test environments.
for optional_mod in ("sherpa_onnx", "webrtcvad"):
    if optional_mod not in sys.modules:
        try:
            __import__(optional_mod)
        except ImportError:
            sys.modules[optional_mod] = SimpleNamespace()

from profiles import Profiles, pin_hash, validate_pin
from uart_bridge import HardwareStatus, UartBridge, encode_pin_config


class FakeSerialBridge:
    """In-memory mock of arm/uart_bridge.S + fpga/arm_lock.v."""

    port = "MOCK-COM5"

    def __init__(self):
        self.control = 0
        self.state = 0          # bits [2:0]: pin_verified, voice_ready, unlock
        self.attempt = 0
        self.replies = []
        self.closed = False

    @property
    def status_word(self) -> int:
        return ((self.attempt & 0x1FF) << 3) | (self.state & 7)

    def simulate_physical_pin_accepted(self) -> int:
        self.attempt = (self.attempt + 1) & 0x1FF
        self.state = 3          # pin_verified=1, voice_ready=1, unlock=0
        return self.attempt

    def write(self, data: bytes) -> int:
        for raw_line in data.decode("ascii").splitlines():
            line = raw_line.strip("\r")
            if not line:
                continue
            if line.upper() == "P":
                self.replies.append(b"PONG\n")
            elif line == "?":
                self.replies.append(f"S{self.status_word:08X}\n".encode("ascii"))
            elif len(line) == 9 and line[0].upper() == "W":
                word = int(line[1:], 16)
                prev_cfg = self.control & 0x1FFFFF
                new_cfg = word & 0x1FFFFF
                self.control = word
                if not (word & (1 << 20)) or prev_cfg != new_cfg:
                    self.state = 0
                elif (self.state == 3) and (word & (1 << 22)) and ((word >> 23) & 0x1FF) == self.attempt:
                    self.state = 5 if (word & (1 << 21)) else 0
                self.replies.append(f"S{self.status_word:08X}\n".encode("ascii"))
            else:
                self.replies.append(b"ERR\n")
        return len(data)

    def flush(self) -> None:
        pass

    def readline(self) -> bytes:
        return self.replies.pop(0) if self.replies else b""

    def close(self) -> None:
        self.closed = True


class TestUartBridgeAndPins(unittest.TestCase):
    def test_pin_encoding_and_validation(self):
        self.assertEqual(encode_pin_config("0122"), 0x0014001A)
        self.assertEqual(encode_pin_config("00000122"), 0x0018001A)
        for invalid in ("", "012", "0124", "012301230", "abcd"):
            with self.assertRaises(ValueError):
                validate_pin(invalid)
            with self.assertRaises(ValueError):
                encode_pin_config(invalid)

    def test_uart_bridge_lifecycle_and_pin_switch(self):
        fake = FakeSerialBridge()
        bridge = UartBridge()
        self.assertEqual(bridge.connect(transport=fake), "MOCK-COM5")
        self.assertTrue(bridge.connected)

        # Arm initial PIN 0122 and verify idempotent arm_profile does not interrupt active entry.
        bridge.arm_profile("Amith", "0122")
        self.assertEqual(fake.control, 0x0014001A)
        tag1 = fake.simulate_physical_pin_accepted()
        st = bridge.arm_profile("Amith", "0122")
        self.assertTrue(st.voice_ready)
        self.assertEqual(st.attempt, tag1)

        # Changing PIN from website immediately resets active attempt and loads new 6-digit PIN.
        st_changed = bridge.arm_profile("Amith", "302133")
        self.assertFalse(st_changed.voice_ready)
        self.assertEqual(fake.control, encode_pin_config("302133"))

        # Wrong voice -> rejects back to IDLE.
        tag2 = fake.simulate_physical_pin_accepted()
        self.assertFalse(bridge.finish(tag2, False))
        self.assertFalse(bridge.status().unlocked)

        # Stale attempt tag must raise ValueError without unlocking.
        tag3 = fake.simulate_physical_pin_accepted()
        with self.assertRaises(ValueError):
            bridge.finish((tag3 + 1) & 0x1FF, True)
        self.assertTrue(bridge.status().voice_ready)

        # Valid voice -> unlocks and restores base control word.
        self.assertTrue(bridge.finish(tag3, True))
        final = bridge.status()
        self.assertEqual(
            (final.pin_verified, final.voice_ready, final.unlocked),
            (True, False, True),
        )
        self.assertEqual(fake.control, encode_pin_config("302133"))

        # Relock clears unlock while keeping profile armed.
        relocked = bridge.relock()
        self.assertFalse(relocked.unlocked)
        self.assertEqual(bridge.active_profile, "Amith")
        self.assertEqual(bridge.active_pin, "302133")

        bridge.disconnect()
        self.assertFalse(bridge.connected)
        self.assertTrue(fake.closed)

    def test_profile_encrypted_pin_create_change_and_backfill(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = Profiles(root)
            dummy_vec = np.array([1.0, 0.0], dtype=np.float32)
            dummy_audio = np.zeros(16000, dtype=np.float32)

            with patch.object(Profiles, "learn_samples", return_value=(dummy_vec, b'[{"vosk":"open door"}]')):
                store.create("Alice", "0122", dummy_audio, "Speak", "open door", dummy_audio)

            self.assertEqual(store.get_pin("Alice"), "0122")
            store.check_pin("Alice", "0122")
            with self.assertRaises(ValueError):
                store.check_pin("Alice", "0123")

            # Change PIN dynamically from website (including changing length from 4 to 6 digits).
            store.change_pin("Alice", "330120")
            self.assertEqual(store.get_pin("Alice"), "330120")
            store.check_pin("Alice", "330120")
            with self.assertRaises(ValueError):
                store.check_pin("Alice", "0122")

            # Simulate a pre-existing profile missing board_pins -> check_pin backfills automatically.
            with closing(sqlite3.connect(store.path)) as db, db:
                db.execute("DELETE FROM board_pins WHERE name='Alice'")
            self.assertIsNone(store.get_pin("Alice"))
            store.check_pin("Alice", "330120")
            self.assertEqual(store.get_pin("Alice"), "330120")

            # Deleting profile via manage() cleans up board_pins too.
            store.manage(["Alice"], [])
            self.assertEqual(store.names(), [])
            self.assertIsNone(store.get_pin("Alice"))


if __name__ == "__main__":
    unittest.main()
