"""Offline speaker verification and single-user PIN enrollment."""
import hashlib
import hmac
import os
import sqlite3
from contextlib import closing
from functools import cached_property
from pathlib import Path

import numpy as np
import sherpa_onnx
import sounddevice as sd
import webrtcvad

RATE = 16000
SECONDS = 5
THRESHOLD = 0.50
MODEL = Path(__file__).parent / "models/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"


def microphones():
    # MME lists the Windows recording endpoints once, including the default mapper.
    devices = sd.query_devices()
    return {d["name"]: i for i, d in enumerate(devices)
            if d["max_input_channels"] and sd.query_hostapis(d["hostapi"])["name"] == "MME"}


def record(device, report):
    frames = []
    channels = min(2, sd.query_devices(device, "input")["max_input_channels"])
    with sd.InputStream(device=device, samplerate=RATE, channels=channels, dtype="float32") as mic:
        for _ in range(SECONDS * 10):
            frame, overflow = mic.read(RATE // 10)
            if overflow:
                raise ValueError("Microphone capture was interrupted. Try recording again.")
            frames.append(frame)
            peak = max(1e-5, float(np.abs(frame).max()))
            report(20 * np.log10(peak))
    audio = np.concatenate(frames)
    return audio[:, np.argmax(np.mean(audio ** 2, axis=0))].copy()


class Gate:
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "voice.db"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS profile "
                       "(id INTEGER PRIMARY KEY CHECK(id=1), salt BLOB, pin BLOB, voice BLOB)")

    @cached_property
    def model(self):
        config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(MODEL), num_threads=2)
        return sherpa_onnx.SpeakerEmbeddingExtractor(config)

    def embedding(self, audio):
        audio = audio - np.mean(audio)
        level = float(np.percentile(np.abs(audio), 99))
        if level < 0.00015:
            raise ValueError("Almost no input reached the app. Check the mic selection, mute key, "
                             "and Windows Settings → System → Sound → Input volume.")
        audio = np.clip(audio * min(64, 0.5 / level), -1, 1)
        pcm = (audio * 32767).astype("<i2")
        blocks = pcm[:len(pcm) // 320 * 320].reshape(-1, 320)
        vad = webrtcvad.Vad(2)
        if sum(vad.is_speech(block.tobytes(), RATE) for block in blocks) < 40:
            raise ValueError("Input detected, but too little clear speech. Speak a full sentence "
                             "while the input meter is moving.")
        stream = self.model.create_stream()
        stream.accept_waveform(RATE, audio)
        stream.input_finished()
        if not self.model.is_ready(stream):
            raise ValueError("More speech is needed. Try a full sentence.")
        vector = np.asarray(self.model.compute(stream), dtype=np.float32)
        norm = np.linalg.norm(vector)
        if not np.isfinite(norm) or norm == 0:
            raise ValueError("Could not measure your voice. Try recording again.")
        return vector / norm

    def profile(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute("SELECT salt, pin, voice FROM profile WHERE id=1").fetchone()

    @staticmethod
    def pin_hash(pin, salt):
        if not 1 <= len(pin) <= 8 or any(digit not in "0123" for digit in pin):
            raise ValueError("Enter one to eight button presses.")
        return hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, 200000)

    def enroll(self, pin, audio):
        voice = self.embedding(audio)
        salt = os.urandom(16)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO profile VALUES (1, ?, ?, ?)",
                       (salt, self.pin_hash(pin, salt), voice.tobytes()))

    def pin_ok(self, pin):
        row = self.profile()
        return bool(row and hmac.compare_digest(self.pin_hash(pin, row[0]), row[1]))

    def verify(self, pin, audio):
        if not self.pin_ok(pin):
            return False
        reference = np.frombuffer(self.profile()[2], dtype=np.float32)
        return float(reference @ self.embedding(audio)) >= THRESHOLD
