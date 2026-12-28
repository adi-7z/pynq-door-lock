"""No model or board required. Run python -m unittest discover -s voice."""
import base64
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import numpy as np
from cryptography.fernet import Fernet

from axi_interface import Port, config, lock_device
from board import Door, audio


class Sim(Port):
    def __init__(self):
        self.state = 0
        self.writes = []

    def status(self):
        return self.state

    def write(self, word):
        self.writes.append(word)
        if not word:
            self.state = 0
        elif word & (1 << 22) and word >> 23 == self.state >> 3:
            self.state = 5 if word & (1 << 21) else 0


class TestDoor(unittest.TestCase):
    def test_gpio_selection(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(RuntimeError):
                lock_device(None, root)
            for index, address in enumerate(("0x40000000", "0x41200000")):
                region = root / f"uio{index}/maps/map0"
                region.mkdir(parents=True)
                (region / "addr").write_text(address)
                (region / "size").write_text("0x10000")
            self.assertEqual(lock_device(None, root), "/dev/uio1")
            with self.assertRaises(RuntimeError):
                lock_device("/dev/uio0", root)
            (region / "size").write_text("0x400")
            with self.assertRaises(RuntimeError):
                lock_device(None, root)

    def setUp(self):
        self.port = Sim()
        self.engine = SimpleNamespace(threshold=.5,
            embedding=lambda x: np.array([1, 0], dtype=np.float32),
            verify_speaker=lambda ref, x: SimpleNamespace(passed=True))
        self.door = Door(":memory:", Fernet.generate_key(), "test-admin-123",
                         self.port, self.engine)
        self.addCleanup(self.door.db.close)
        clip = base64.b64encode(bytes(16000)).decode()
        self.data = dict(name="Lab", pin="0122", password="test-admin-123",
                         first=clip, second=clip, attempt=9)
        self.ask("create")
        self.data.update(self.ask("select"))

    def ask(self, op):
        return self.door.request(op, self.data)

    def test_pass_and_lock(self):
        self.assertEqual(self.port.word, 0x14001a)
        self.port.state = 9*8+3
        self.assertEqual(self.ask("voice")["message"], "Unlocked.")
        self.assertEqual(self.port.writes[-1], self.port.word)
        self.ask("lock")
        self.assertEqual(self.port.state, 0)

    def test_wrong_voice(self):
        self.port.state = 75
        self.engine.verify_speaker = lambda *_: SimpleNamespace(passed=False)
        self.ask("voice")
        self.assertEqual(self.port.state, 0)

    def test_stale(self):
        self.port.state = 75
        def delayed(*_):
            self.port.state = 83
            return SimpleNamespace(passed=True)
        self.engine.verify_speaker = delayed
        with self.assertRaises(ValueError):
            self.ask("voice")
        self.assertEqual(self.port.state, 83)
        self.ask("select")
        with self.assertRaises(ValueError):
            self.ask("status")

    def test_admin(self):
        self.data["password"] = "wrong"
        with self.assertRaises(ValueError):
            self.ask("delete")
        self.data.update(password="test-admin-123", pin="00000122")
        self.ask("replace")
        self.ask("select")
        self.assertEqual(self.port.word, 0x18001a)
        self.ask("delete")
        self.assertFalse(self.ask("list")["names"])

    def test_validation(self):
        for p in ("", "123", "0124", "012301230"):
            with self.assertRaises(ValueError):
                config(p)
        with self.assertRaises(ValueError):
            audio("AAAA")
        with self.assertRaises(ValueError):
            self.ask("voice")

