"""Board-only profile store. Leave the Windows profile database unchanged."""
import base64
import hmac
import re
import secrets
import sqlite3
import time

import numpy as np
from cryptography.fernet import Fernet


def audio(encoded):
    raw = base64.b64decode(encoded, validate=True)
    if len(raw) % 2 or not 16000 <= len(raw) <= 160000:
        raise ValueError("Record 0.5 to 5 seconds.")
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768


class Door:
    def __init__(self, path, key, admin, port, engine, phrase=None):
        if len(admin) < 12 or not admin.isascii():
            raise ValueError("Set an ASCII admin password of at least 12 characters.")
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS users "
                        "(name TEXT PRIMARY KEY COLLATE NOCASE, secret BLOB, phrase_mode INTEGER)")
        self.cipher = Fernet(key)
        self.admin, self.port, self.engine, self.phrase = admin, port, engine, phrase
        self.failures = []
        self.reset()

    def reset(self):
        self.token = self.name = self.reference = self.words = None
        self.port.select(None)

    def manage(self, op, name, data):
        now = time.monotonic()
        self.failures = [t for t in self.failures if now - t < 60]
        if len(self.failures) >= 5:
            raise ValueError("Wait one minute before retrying.")
        if not hmac.compare_digest(self.admin.encode(), data["password"].encode()):
            self.failures.append(now)
            raise ValueError("Incorrect admin password.")
        self.failures.clear()
        if not name or len(name) > 48:
            raise ValueError("Enter a name of up to 48 characters.")
        self.reset()
        if op == "delete":
            with self.db:
                self.db.execute("DELETE FROM users WHERE name=?", (name,))
            return "Profile removed."
        from axi_interface import config
        pin = data["pin"]
        config(pin)
        words = " ".join(data.get("words", "").lower().split()) if self.phrase else ""
        if self.phrase and not re.fullmatch("[a-z']+( [a-z']+){0,7}", words):
            raise ValueError("Use 1 to 8 English words.")
        clips = [audio(data[k]) for k in ("first", "second")]
        a, b = [self.engine.embedding(x) for x in clips]
        if not np.isfinite(a @ b) or a @ b < self.engine.threshold:
            raise ValueError("Voices differ. Repeat both samples.")
        if self.phrase:
            for clip in clips:
                self.phrase(clip, words)
        ref = (a + b) / np.linalg.norm(a + b)
        secret = self.cipher.encrypt(pin.encode() + b":" + words.encode() + b":" +
                                     ref.astype("<f4").tobytes())
        with self.db:
            if op == "create":
                try:
                    self.db.execute("INSERT INTO users VALUES (?,?,?)", (name, secret, bool(words)))
                except sqlite3.IntegrityError:
                    raise ValueError("Name already exists. Use Replace.")
            elif not self.db.execute("UPDATE users SET secret=?,phrase_mode=? WHERE name=?",
                                     (secret, bool(words), name)).rowcount:
                raise ValueError("Unknown profile.")
        return "Saved. Select the profile to start."

    def request(self, op, d):
        name = d.get("name", "").strip()
        if op == "list":
            return dict(names=[r[0] for r in self.db.execute("SELECT name FROM users ORDER BY name")],
                        phrase=bool(self.phrase))
        if op in ("create", "replace", "delete"):
            return dict(message=self.manage(op, name, d))
        if op == "select":
            self.reset()
            row = self.db.execute("SELECT secret FROM users WHERE name=?", (name,)).fetchone()
            if not row:
                raise ValueError("Unknown profile.")
            pin, words, ref = self.cipher.decrypt(row[0]).split(b":", 2)
            if words and not self.phrase:
                raise ValueError("This profile needs Vosk.")
            self.reference = np.frombuffer(ref, dtype="<f4")
            self.words = words.decode()
            self.port.select(pin.decode())
            self.token = secrets.token_hex(24)
            return dict(token=self.token)
        if not self.token or not hmac.compare_digest(self.token, d["token"]):
            raise ValueError("Select a profile again.")
        if op == "lock":
            self.reset()
            return dict(message="Locked.")
        s = self.port.status()
        if op == "status":
            return dict(ready=bool(s & 2), unlocked=bool(s & 4), attempt=s >> 3)
        if op != "voice" or not s & 2 or d["attempt"] != s >> 3:
            raise ValueError("Enter the PIN again.")
        passed = False
        try:
            clip = audio(d["first"])
            if self.engine.verify_speaker(self.reference, clip).passed:
                if self.words:
                    self.phrase(clip, self.words)
                passed = True
        except ValueError:
            pass
        ok = self.port.finish(s >> 3, passed)
        return dict(message="Unlocked." if ok else "Rejected. Enter the PIN again.")

