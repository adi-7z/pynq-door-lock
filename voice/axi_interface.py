"""Single-owner AXI GPIO interface. Map only the lock GPIO via Linux UIO."""
import mmap
import os
import re
import time
from pathlib import Path


def lock_device(requested=None, sysfs=Path("/sys/class/uio")):
    """Only map the GPIO assigned in the PYNQ-Z2 hardware handoff."""
    matches = []
    for device in sysfs.glob("uio[0-9]*"):
        region = device / "maps/map0"
        if not (region / "addr").is_file():
            continue
        if (int((region / "addr").read_text(), 0) == 0x41200000 and
                int((region / "size").read_text(), 0) >= 4096):
            matches.append("/dev/" + device.name)
    if len(matches) != 1 or (requested and requested != matches[0]):
        raise RuntimeError("Expected one lock UIO map at 0x41200000. Check the device tree and LOCK_UIO.")
    return matches[0]


def config(pin):
    if not re.fullmatch("[0-3]{4,8}", pin):
        raise ValueError("Use 4 to 8 digits between 0 and 3.")
    return (1 << 20) | (len(pin) << 16) | int(pin, 4)


class Port:
    def __init__(self, device=None):
        import fcntl
        self.fd = os.open(lock_device(device), os.O_RDWR | os.O_SYNC)
        fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.io = memoryview(mmap.mmap(self.fd, 4096)).cast("I")
        self.select(None)

    def write(self, word):
        self.io[0] = word

    def status(self):
        return self.io[2]

    def select(self, pin):
        self.write(0)
        self.word = 0
        time.sleep(.001)
        if self.status() & 7:
            raise RuntimeError("GPIO reset failed")
        if pin:
            self.word = config(pin)
            self.write(self.word)

    def finish(self, attempt, passed):
        if self.status() != (attempt << 3 | 3):
            raise ValueError("Attempt expired. Enter the PIN again.")
        result = self.word | (attempt << 23) | (int(passed) << 21)
        self.write(result)
        try:
            self.write(result | (1 << 22))
            for _ in range(100):
                status = self.status()
                if not status & 2:
                    return passed and bool(status & 4)
                time.sleep(.001)
        finally:
            self.write(self.word)
        self.select(None)
        raise RuntimeError("GPIO acknowledgement timeout")
