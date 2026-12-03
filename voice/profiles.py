"""Local named profiles and the WinUI worker's JSON-lines interface."""
import io
import json
import os
import sqlite3
import sys
import wave
from contextlib import closing
from pathlib import Path

import numpy as np
from engine import Gate, RATE, THRESHOLD, hmac, microphones, record


class Profiles(Gate):
    def __init__(self, directory):
        super().__init__(directory)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS profiles "
                       "(name TEXT PRIMARY KEY COLLATE NOCASE, salt BLOB NOT NULL, "
                       "pin BLOB NOT NULL, voice BLOB NOT NULL, sample_wav BLOB)")
            db.execute("INSERT OR IGNORE INTO profiles SELECT 'Original profile', salt, pin, "
                       "voice, NULL FROM profile WHERE id=1")

            db.execute("CREATE TABLE IF NOT EXISTS ordering (name TEXT PRIMARY KEY COLLATE NOCASE, pos INTEGER)")
            
    def manage(self, original, ordered):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            current = self.names()
            if original != current or len(set(ordered)) != len(ordered) or not set(ordered) <= set(current):
                raise ValueError("Profiles changed. Reopen Edit.")
            for name in set(current) - set(ordered):
                db.execute("DELETE FROM profiles WHERE name=?", (name,))
                if name == "Original profile":
                    db.execute("DELETE FROM profile WHERE id=1")
            db.execute("DELETE FROM ordering")
            db.executemany("INSERT INTO ordering VALUES (?,?)", ((name,i) for i,name in enumerate(ordered)))

    def names(self):
        with closing(sqlite3.connect(self.path)) as db:
            return [row[0] for row in db.execute("SELECT p.name FROM profiles p LEFT JOIN ordering o ON p.name=o.name ORDER BY o.pos IS NULL,o.pos,p.name")]

    def create(self, name, pin, audio):
        name = name.strip()
        if not name or len(name) > 48:
            raise ValueError("Enter a profile name (1–48 characters).")
        voice = self.embedding(audio)
        sample = io.BytesIO()
        with wave.open(sample, "wb") as wav:
            wav.setparams((1, 2, RATE, 0, "NONE", ""))
            wav.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
        salt = os.urandom(16)
        with closing(sqlite3.connect(self.path)) as db, db:
            try:
                db.execute("INSERT INTO profiles VALUES (?, ?, ?, ?, ?)",
                           (name, salt, self.pin_hash(pin, salt), voice.tobytes(), sample.getvalue()))
            except sqlite3.IntegrityError as exc:
                raise ValueError("That profile name is taken.") from exc

    def reference(self, name, pin):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT salt, pin, voice FROM profiles WHERE name=?", (name,)).fetchone()
        if not row or not hmac.compare_digest(row[1], self.pin_hash(pin, row[0])):
            raise ValueError("Incorrect PIN.")
        return np.frombuffer(row[2], dtype=np.float32)


def send(**data):
    print(json.dumps(data), flush=True)


def handle(request, profiles):
    devices = microphones()
    action = request["action"]
    if action == "list":
        send(names=profiles.names(), devices=list(devices))
        return
    if action == "manage":
        profiles.manage(request["original"], request["ordered"])
        send(ok=True)
        return
    name = request["name"].strip()
    pin = request["pin"]
    if action == "create":
        if not name or len(name) > 48 or name.lower() in [n.lower() for n in profiles.names()]:
            raise ValueError("Choose an unused profile name (1–48 characters).")
    elif action == "login":
        reference = profiles.reference(name, pin)
    else:
        raise ValueError("Unknown action.")
    device = devices.get(request["device"])
    if device is None:
        raise ValueError("Select a connected microphone.")
    audio = record(device, lambda level: send(level=float(level)))
    if action == "create":
        profiles.create(name, pin, audio)
    elif float(reference @ profiles.embedding(audio)) < THRESHOLD:
        raise ValueError("Voice didn’t match.")
    send(ok=True)


if __name__ == "__main__":
    try:
        handle(json.loads(sys.stdin.readline()), Profiles(Path(os.environ["LOCALAPPDATA"]) / "PBLVoiceGate"))
    except Exception as error:
        send(error=str(error))
