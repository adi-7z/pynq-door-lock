"""Run on Linux with two distinct 16 kHz PCM16 mono recordings."""
import resource
import sys
import time
import wave
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "voice"))
from engine import SpeakerVerifier, RATE


def read(path):
    with wave.open(path, "rb") as w:
        if (w.getnchannels(), w.getframerate(), w.getsampwidth()) != (1, RATE, 2):
            raise ValueError("Expected 16 kHz mono PCM16")
        return np.frombuffer(w.readframes(5 * RATE), dtype="<i2").astype(np.float32) / 32768


if __name__ == "__main__":
    engine = SpeakerVerifier()
    ref, trial = map(read, sys.argv[1:])
    t = time.monotonic()
    vector = engine.embedding(ref)
    mid = time.monotonic()
    result = engine.verify_speaker(vector, trial)
    print(result, "cold seconds", mid-t, "warm seconds", time.monotonic()-mid,
          "peak KiB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)

