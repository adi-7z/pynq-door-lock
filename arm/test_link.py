"""Exercise the board's Python handshake against Icarus with raw button inputs."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "voice"))
from axi_interface import Port


class Link(Port):
    def __init__(self, sim):
        self.sim = sim
        self.select(None)

    def write(self, word):
        self.control = word
        self.tick()

    def tick(self, buttons=0, cycles=3):
        print(f"{self.control:x} {buttons:x} {cycles}", file=self.sim.stdin, flush=True)
        return int(self.sim.stdout.readline(), 16)

    def status(self):
        return self.tick()

    def enter(self, pin):
        for digit in pin:
            self.tick(1 << int(digit), 4)  # contact bounce
            self.tick(0, 5)
            self.tick(1 << int(digit), 40)
            self.tick(0, 40)
        return self.tick(0, 2600)


class TestLink(unittest.TestCase):
    def test_handshake(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "link.vvp"
            if os.getenv("LOCK_TEST_VVP"):
                image = Path(os.environ["LOCK_TEST_VVP"]).resolve(strict=True)
            else:
                subprocess.run(["iverilog", "-g2012", "-s", "tb_link", "-o", image,
                            "buttons.v", "pin_lock.v", "arm_lock.v", "tb_link.v"],
                           cwd=ROOT / "fpga", check=True)
            with subprocess.Popen(["vvp", "-i", image], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True) as sim:
                try:
                    p = Link(sim)
                    for pin in ("0122", "00001", "333333", "0101010", "00000122"):
                        p.select(pin)
                        self.assertEqual(p.enter(pin + "1") & 7, 0)
                        p.tick(0, 1000)
                        s = p.enter(pin)
                        self.assertEqual(s & 7, 3)
                        self.assertFalse(p.finish(s >> 3, False))
                        s = p.enter(pin)
                        self.assertTrue(p.finish(s >> 3, True))
                        self.assertEqual(p.tick(15, 30) & 7, 0)
                        p.tick(0, 30)
                    s = p.enter(pin)
                    self.assertEqual(p.tick(0, 31000) & 7, 0)
                    self.assertEqual(p.enter(pin) & 7, 3)
                    with self.assertRaises(ValueError):
                        p.finish(s >> 3, True)
                    p.select("0122")
                    self.assertEqual(p.status() & 7, 0)
                finally:
                    sim.stdin.close()
                    sim.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
