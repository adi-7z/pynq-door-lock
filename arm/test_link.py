"""End-to-end co-simulation: UartBridge <-> Cortex-A9 UART protocol <-> Verilog RTL."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "voice"))
from uart_bridge import UartBridge


class SimulatedCortexA9Transport:
    """Emulates arm/uart_bridge.S ASCII UART framing backed by Icarus Verilog tb_link."""

    port = "SIM-COM"

    def __init__(self, sim_proc):
        self.sim = sim_proc
        self.control = 0
        self._rx_buf = bytearray()
        self._tx_queue = bytearray()

    def write(self, data: bytes) -> int:
        for byte in data:
            if byte == ord("\r"):
                continue
            if byte == ord("\n"):
                line = bytes(self._rx_buf).decode("ascii", errors="replace")
                self._rx_buf.clear()
                self._dispatch(line)
            else:
                if len(self._rx_buf) < 15:
                    self._rx_buf.append(byte)
                else:
                    self._rx_buf = bytearray(b"X" * 16)
        return len(data)

    def flush(self) -> None:
        pass

    def readline(self) -> bytes:
        idx = self._tx_queue.find(b"\n")
        if idx == -1:
            return b""
        out = bytes(self._tx_queue[: idx + 1])
        del self._tx_queue[: idx + 1]
        return out

    def close(self) -> None:
        pass

    def tick(self, buttons: int = 0, cycles: int = 3) -> int:
        print(f"{self.control:x} {buttons:x} {cycles}", file=self.sim.stdin, flush=True)
        return int(self.sim.stdout.readline(), 16)

    def enter_buttons(self, pin: str) -> int:
        for digit in pin:
            self.tick(1 << int(digit), 4)   # simulated contact bounce
            self.tick(0, 5)
            self.tick(1 << int(digit), 40)  # stable >= 10 ms debounced press
            self.tick(0, 40)
        return self.tick(0, 2600)           # 1.5 s inactivity + 1.0 s success LED pulse

    def _dispatch(self, line: str) -> None:
        if not line:
            return
        if line in ("P", "p"):
            self._tx_queue.extend(b"PONG\n")
        elif line == "?":
            status = self.tick()
            self._tx_queue.extend(f"S{status:08X}\n".encode("ascii"))
        elif len(line) == 9 and line[0] in ("W", "w") and re.fullmatch(r"[0-9A-Fa-f]{8}", line[1:]):
            self.control = int(line[1:], 16)
            status = self.tick()
            self._tx_queue.extend(f"S{status:08X}\n".encode("ascii"))
        else:
            self._tx_queue.extend(b"ERR\n")


class TestUartRtlLink(unittest.TestCase):
    def test_full_uart_to_rtl_handshake_and_pin_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "link.vvp"
            if os.getenv("LOCK_TEST_VVP"):
                image = Path(os.environ["LOCK_TEST_VVP"]).resolve(strict=True)
            else:
                subprocess.run(
                    ["iverilog", "-g2012", "-s", "tb_link", "-o", str(image),
                     "buttons.v", "pin_lock.v", "arm_lock.v", "tb_link.v"],
                    cwd=ROOT / "fpga",
                    check=True,
                )
            with subprocess.Popen(
                ["vvp", "-i", str(image)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            ) as sim:
                bridge = UartBridge()
                transport = SimulatedCortexA9Transport(sim)
                try:
                    self.assertEqual(bridge.connect(transport=transport), "SIM-COM")
                    self.assertTrue(bridge.connected)

                    # Verify live PIN changes across 4..8 digit base-4 PINs (including leading zeros).
                    for pin in ("0122", "00001", "302133", "0101010", "00000122"):
                        st = bridge.arm_profile("Amith", pin)
                        self.assertEqual(st.raw & 7, 0)

                        # Wrong PIN (extra digit) must be rejected and flash LEDs.
                        self.assertEqual(transport.enter_buttons(pin + "1") & 7, 0)
                        transport.tick(0, 1000)

                        # Correct PIN -> voice rejected -> returns to IDLE (0).
                        transport.enter_buttons(pin)
                        hw = bridge.status()
                        self.assertTrue(hw.pin_verified and hw.voice_ready and not hw.unlocked)
                        self.assertFalse(bridge.finish(hw.attempt, False))
                        self.assertEqual(bridge.status().raw & 7, 0)

                        # Correct PIN -> voice accepted -> UNLOCKED (status[2:0] == 5).
                        transport.enter_buttons(pin)
                        hw = bridge.status()
                        self.assertTrue(hw.voice_ready)
                        self.assertTrue(bridge.finish(hw.attempt, True))
                        self.assertTrue(bridge.status().unlocked)

                        # 4-button physical reset chord relocks the PL.
                        self.assertEqual(transport.tick(0b1111, 30) & 7, 0)
                        transport.tick(0, 30)
                        self.assertFalse(bridge.status().unlocked)

                    # 30-second hardware voice window expiry & stale attempt rejection.
                    transport.enter_buttons(pin)
                    expired_attempt = bridge.status().attempt
                    self.assertEqual(transport.tick(0, 31000) & 7, 0)
                    transport.enter_buttons(pin)
                    self.assertTrue(bridge.status().voice_ready)
                    with self.assertRaises(ValueError):
                        bridge.finish(expired_attempt, True)

                    # Software relock clears state cleanly.
                    bridge.select(None)
                    self.assertEqual(bridge.status().raw & 7, 0)
                finally:
                    bridge.disconnect()
                    sim.stdin.close()
                    sim.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
