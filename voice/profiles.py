"""Local named profiles and the WinUI worker's JSON-lines interface."""
import io
import json
import os
import re
import sqlite3
import sys
import wave
from contextlib import closing
from pathlib import Path

import numpy as np
from engine import Gate, RATE, THRESHOLD, hmac, microphones, record


def challenge(prompt, answer):
    prompt = prompt.strip()
    words = answer.lower().strip().split()
    if not 1 <= len(prompt) <= 100 or not 1 <= len(words) <= 8 or not all(
            re.fullmatch(r"[a-z]+(?:'[a-z]+)?", w) for w in words):
        raise ValueError("Enter a prompt and an English answer of 1–8 words. Spell out numbers.")
    return prompt, " ".join(words)


def check_answer(audio, expected):
    from vosk import Model, KaldiRecognizer, SetLogLevel
    SetLogLevel(-1)
    model = Model(str(Path(__file__).parent / "models/vosk-model-small-en-us-0.15"))
    recognizer = KaldiRecognizer(model, RATE)
    audio = audio - np.mean(audio)
    gain = min(64, 0.5 / max(float(np.percentile(np.abs(audio), 99)), 0.0001))
    pcm = (np.clip(audio * gain, -1, 1) * 32767).astype("<i2").tobytes()
    segments = []
    for i in range(0, len(pcm), 8000):
        if recognizer.AcceptWaveform(pcm[i:i+8000]):
            segments.append(json.loads(recognizer.Result())["text"])
    segments.append(json.loads(recognizer.FinalResult())["text"])
    if " ".join(" ".join(segments).split()) != expected:
        raise ValueError("Spoken answer didn’t match. Say just the answer.")


class Profiles(Gate):
    def __init__(self, directory):
        super().__init__(directory)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS profiles "
                       "(name TEXT PRIMARY KEY COLLATE NOCASE, salt BLOB NOT NULL, "
                       "pin BLOB NOT NULL, voice BLOB NOT NULL, sample_wav BLOB)")
            db.execute("INSERT OR IGNORE INTO profiles SELECT 'Original profile', salt, pin, "
                       "voice, NULL FROM profile WHERE id=1")

            db.execute("CREATE TABLE IF NOT EXISTS challenges (name TEXT PRIMARY KEY COLLATE NOCASE, prompt TEXT, answer TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS ordering (name TEXT PRIMARY KEY COLLATE NOCASE, pos INTEGER)")
            
    def prompts(self):
        with closing(sqlite3.connect(self.path)) as db:
            return dict(db.execute("SELECT name,prompt FROM challenges"))

    def update_challenge(self, name, prompt, answer):
        prompt, answer = challenge(prompt, answer)
        with closing(sqlite3.connect(self.path)) as db, db:
            if not db.execute("INSERT OR REPLACE INTO challenges SELECT name,?,? FROM profiles WHERE name=?",
                              (prompt, answer, name)).rowcount:
                raise ValueError("Profile no longer exists.")

    def manage(self, original, ordered):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            current = self.names()
            if original != current or len(set(ordered)) != len(ordered) or not set(ordered) <= set(current):
                raise ValueError("Profiles changed. Reopen Edit.")
            for name in set(current) - set(ordered):
                db.execute("DELETE FROM profiles WHERE name=?", (name,))
                db.execute("DELETE FROM challenges WHERE name=?", (name,))
                if name == "Original profile":
                    db.execute("DELETE FROM profile WHERE id=1")
            db.execute("DELETE FROM ordering")
            db.executemany("INSERT INTO ordering VALUES (?,?)", ((name,i) for i,name in enumerate(ordered)))

    def names(self):
        with closing(sqlite3.connect(self.path)) as db:
            return [row[0] for row in db.execute("SELECT p.name FROM profiles p LEFT JOIN ordering o ON p.name=o.name ORDER BY o.pos IS NULL,o.pos,p.name")]

    def create(self, name, pin, audio, prompt, answer):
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
                db.execute("INSERT INTO challenges VALUES (?,?,?)", (name,prompt,answer))
            except sqlite3.IntegrityError as exc:
                raise ValueError("That profile name is taken.") from exc

    def reference(self, name, pin):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT p.salt,p.pin,p.voice,c.answer FROM profiles p LEFT JOIN challenges c ON p.name=c.name WHERE p.name=?", (name,)).fetchone()
        if not row or not hmac.compare_digest(row[1], self.pin_hash(pin, row[0])):
            raise ValueError("Incorrect PIN.")
        if not row[3]:
            raise ValueError("Set a spoken answer in Profiles → Edit first.")
        return np.frombuffer(row[2], dtype=np.float32), row[3]


def send(**data):
    print(json.dumps(data), flush=True)


def handle(request, profiles):
    devices = microphones()
    action = request["action"]
    if action == "list":
        send(names=profiles.names(), devices=list(devices), prompts=profiles.prompts())
        return
    if action == "manage":
        profiles.manage(request["original"], request["ordered"])
        send(ok=True)
        return
    name = request["name"].strip()
    if action == "challenge":
        profiles.update_challenge(name, request["prompt"], request["answer"])
        send(ok=True)
        return
    pin = request["pin"]
    if action == "create":
        prompt, answer = challenge(request["prompt"], request["answer"])
        if not name or len(name) > 48 or name.lower() in [n.lower() for n in profiles.names()]:
            raise ValueError("Choose an unused profile name (1–48 characters).")
    elif action == "login":
        reference, answer = profiles.reference(name, pin)
    else:
        raise ValueError("Unknown action.")
    device = devices.get(request["device"])
    if device is None:
        raise ValueError("Select a connected microphone.")
    audio = record(device, lambda level: send(level=float(level)))
    check_answer(audio, answer)
    if action == "create":
        profiles.create(name, pin, audio, prompt, answer)
    elif float(reference @ profiles.embedding(audio)) < THRESHOLD:
        raise ValueError("Voice didn’t match.")
    send(ok=True)


if __name__ == "__main__":
    try:
        handle(json.loads(sys.stdin.readline()), Profiles(Path(os.environ["LOCALAPPDATA"]) / "PBLVoiceGate"))
    except Exception as error:
        send(error=str(error))
