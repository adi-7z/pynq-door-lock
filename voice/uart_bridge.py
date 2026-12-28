"""Thread-safe host client for the Cortex-A9 UART0 <-> AXI GPIO bridge."""
from dataclasses import dataclass
import re
import threading
import time


def encode_pin_config(pin: str) -> int:
    """Pack a 4..8 digit base-4 PIN into AXI GPIO channel 1 bits [20:0]."""
    if not isinstance(pin, str) or not re.fullmatch(r"[0-3]{4,8}", pin):
        raise ValueError("Use 4 to 8 digits between 0 and 3.")
    return (1 << 20) | (len(pin) << 16) | int(pin, 4)


@dataclass(frozen=True)
class HardwareStatus:
    """Decoded AXI GPIO channel 2 status word (0x41200008)."""
    raw: int = 0

    @property
    def pin_verified(self) -> bool:
        return bool(self.raw & 1)

    @property
    def voice_ready(self) -> bool:
        return bool(self.raw & 2)

    @property
    def unlocked(self) -> bool:
        return bool(self.raw & 4)

    @property
    def attempt(self) -> int:
        return (self.raw >> 3) & 0x1FF

    @classmethod
    def from_word(cls, word: int) -> "HardwareStatus":
        return cls(int(word) & 0xFFFFFFFF)


def available_ports() -> list[tuple[str, str]]:
    """Return [(device, label), ...] with likely FTDI/FPGA UART ports first."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    ports = list(list_ports.comports())

    def priority(info) -> tuple[int, str]:
        text = f"{info.description} {info.manufacturer} {info.hwid}".lower()
        preferred = any(k in text for k in ("ftdi", "usb serial", "digilent", "xilinx", "uart"))
        return (0 if preferred else 1, info.device)

    ports.sort(key=priority)
    return [(p.device, f"{p.device} — {p.description}" if p.description else p.device) for p in ports]


class UartBridge:
    """Serial bridge controller matching arm/uart_bridge.S and fpga/arm_lock.v."""

    def __init__(self):
        self._lock = threading.RLock()
        self._io = None
        self.port_name: str | None = None
        self.base_word: int = 0
        self.active_profile: str | None = None
        self.active_pin: str | None = None
        self.last_status = HardwareStatus(0)

    @property
    def connected(self) -> bool:
        return self._io is not None

    def _close_locked(self) -> None:
        io, self._io = self._io, None
        self.port_name = None
        self.base_word = 0
        self.active_profile = None
        self.active_pin = None
        self.last_status = HardwareStatus(0)
        if io is not None:
            try:
                io.close()
            except Exception:
                pass

    def disconnect(self) -> None:
        with self._lock:
            if self._io is not None:
                try:
                    self._io.write(b"\nW00000000\n")
                    self._io.flush()
                except Exception:
                    pass
            self._close_locked()

    def connect(self, port: str | None = None, *, transport=None) -> str:
        """Connect to a specific COM port, auto-detect, or attach a test transport."""
        with self._lock:
            self.disconnect()
            if transport is not None:
                self._io = transport
                self.port_name = getattr(transport, "port", "sim")
                try:
                    self._handshake_locked()
                    self.select(None)
                except Exception:
                    self._close_locked()
                    raise
                return self.port_name

            try:
                import serial
            except ImportError as exc:
                raise RuntimeError("pyserial is not installed. Run Setup Door Lock.bat.") from exc

            candidates = [port] if port else [dev for dev, _ in available_ports()]
            if not candidates:
                raise RuntimeError("No COM ports detected. Connect the PYNQ-Z2 PROG-UART cable.")

            last_error = None
            for candidate in candidates:
                ser = None
                try:
                    ser = serial.Serial(
                        candidate,
                        baudrate=115200,
                        timeout=0.35 if port else 0.25,
                        write_timeout=0.35,
                    )
                    ser.reset_input_buffer()
                    ser.reset_output_buffer()
                    self._io = ser
                    self.port_name = candidate
                    self._handshake_locked()
                    self.select(None)
                    return candidate
                except Exception as exc:
                    last_error = exc
                    self._io = None
                    self.port_name = None
                    if ser is not None:
                        try:
                            ser.close()
                        except Exception:
                            pass
            if port:
                raise RuntimeError(
                    f"No UART bridge responded on {port}. Program the board with .\\arm\\board.ps1 Bridge."
                ) from last_error
            raise RuntimeError(
                "No PYNQ-Z2 UART bridge responded on any COM port. Run .\\arm\\board.ps1 Bridge first."
            ) from last_error

    def _handshake_locked(self) -> None:
        self._io.write(b"\n")
        self._io.flush()
        if hasattr(self._io, "reset_input_buffer"):
            time.sleep(0.02)
            self._io.reset_input_buffer()
        self._io.write(b"P\n")
        self._io.flush()
        reply = ""
        for _ in range(2):
            reply = self._io.readline().decode("ascii", errors="replace").strip()
            if reply == "PONG":
                return
            if reply != "ERR":
                break
        raise RuntimeError(f"Unexpected bridge handshake reply: {reply!r}")

    def _command_locked(self, cmd: str) -> str:
        if self._io is None:
            raise RuntimeError("PYNQ-Z2 UART bridge is not connected.")
        try:
            self._io.write((cmd + "\n").encode("ascii"))
            self._io.flush()
            raw = self._io.readline()
        except Exception as exc:
            self._close_locked()
            raise RuntimeError("Lost serial connection to PYNQ-Z2.") from exc
        if not raw:
            self._close_locked()
            raise RuntimeError("Timed out waiting for PYNQ-Z2 UART bridge.")
        reply = raw.decode("ascii", errors="replace").strip()
        if reply == "ERR":
            raise RuntimeError(f"Bridge rejected command {cmd!r}.")
        return reply

    def _parse_status_locked(self, reply: str) -> HardwareStatus:
        if len(reply) != 9 or not reply.startswith("S"):
            raise RuntimeError(f"Malformed status frame from bridge: {reply!r}")
        try:
            word = int(reply[1:], 16)
        except ValueError as exc:
            raise RuntimeError(f"Invalid hex status from bridge: {reply!r}") from exc
        self.last_status = HardwareStatus.from_word(word)
        return self.last_status

    def write_word(self, word: int) -> HardwareStatus:
        with self._lock:
            reply = self._command_locked(f"W{word & 0xFFFFFFFF:08X}")
            return self._parse_status_locked(reply)

    def status(self) -> HardwareStatus:
        with self._lock:
            reply = self._command_locked("?")
            return self._parse_status_locked(reply)

    def select(self, pin: str | None) -> HardwareStatus:
        """Reset the PL session and optionally arm a new 4..8 digit base-4 PIN."""
        with self._lock:
            word = encode_pin_config(pin) if pin is not None else 0
            self.base_word = 0
            st = self.write_word(0)
            if st.raw & 7:
                time.sleep(0.002)
                st = self.status()
                if st.raw & 7:
                    raise RuntimeError("FPGA lock reset failed (release all board buttons and retry).")
            if pin is None:
                self.active_pin = None
                self.active_profile = None
                return st
            self.base_word = word
            self.active_pin = pin
            return self.write_word(self.base_word)

    def arm_profile(self, name: str, pin: str) -> HardwareStatus:
        """Ensure the given profile and PIN are loaded on the FPGA without interrupting active entry."""
        with self._lock:
            word = encode_pin_config(pin)
            if self.active_profile == name and self.active_pin == pin and self.base_word == word:
                return self.status()
            st = self.select(pin)
            self.active_profile = name
            return st

    def relock(self) -> HardwareStatus:
        """Clear the unlocked state in the FPGA and re-arm the selected profile if present."""
        with self._lock:
            profile, pin = self.active_profile, self.active_pin
            st = self.select(pin)
            self.active_profile = profile if pin else None
            return st

    def finish(self, attempt: int, passed: bool) -> bool:
        """Deliver the voice verification decision for the matching 9-bit hardware attempt tag."""
        with self._lock:
            st = self.status()
            if (st.raw & 7) != 3 or st.attempt != (attempt & 0x1FF):
                raise ValueError("Attempt expired on the board. Enter your PIN on BTN0–BTN3 again.")
            result = self.base_word | ((attempt & 0x1FF) << 23) | (int(bool(passed)) << 21)
            self.write_word(result)
            try:
                st = self.write_word(result | (1 << 22))
                for _ in range(50):
                    if not st.voice_ready:
                        return bool(passed) and st.unlocked
                    time.sleep(0.001)
                    st = self.status()
            finally:
                self.write_word(self.base_word)
            self.select(None)
            raise RuntimeError("FPGA voice handshake timed out.")
