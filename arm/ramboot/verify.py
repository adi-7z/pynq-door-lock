"""Exercise the actual ARM-to-PL path on an LED-only lab board."""
import platform
import time
from axi_interface import Port, lock_device

print(platform.machine(), platform.python_version(), lock_device())
port = Port()
try:
    for expected in (False, True):
        port.select("0122")
        print("Press BTN0 BTN1 BTN2 BTN2. Simulated voice result", int(expected), flush=True)
        deadline = time.monotonic() + 45
        while True:
            status = port.status()
            if status & 7 == 3:
                break
            if time.monotonic() >= deadline:
                raise TimeoutError("No complete PIN received")
            time.sleep(.02)
        port.finish(status >> 3, expected)
        if port.status() & 7 != (5 if expected else 0):
            raise RuntimeError("Unexpected unlock state")
        print("PASS", int(expected))
finally:
    port.select(None)
print("PASS ARM Python GPIO. Relocked.")
