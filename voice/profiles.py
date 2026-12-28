"""Local named profiles, spoken-phrase verification, and encrypted board PINs."""
from contextlib import closing
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import hmac
import io
import json
import os
from pathlib import Path
import re
import sqlite3
from threading import Lock
import wave

from cryptography.fernet import Fernet, InvalidToken
import numpy as np

from engine import SpeakerVerifier, RATE, THRESHOLD


def validate_pin(pin: str) -> str:
    if not isinstance(pin, str) or not re.fullmatch(r"[0-3]{4,8}", pin):
        raise ValueError("Enter a 4 to 8 digit PIN using digits 0–3.")
    return pin


def pin_hash(pin: str, salt: bytes) -> bytes:
    if not isinstance(pin, str) or not 1 <= len(pin) <= 8 or any(d not in "0123" for d in pin):
        raise ValueError("Enter a 4 to 8 digit PIN using digits 0–3.")
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, 200000)


@dataclass(frozen=True)
class VoiceResult:
    passed: bool
    speaker_similarity: float | None = None
    reason: str | None = None


def challenge(prompt, answer):
    prompt = prompt.strip()
    words = answer.lower().strip().split()
    if not 1 <= len(prompt) <= 100 or not 1 <= len(words) <= 8 or not all(
            re.fullmatch(r"[a-z]+(?:'[a-z]+)?", w) for w in words):
        raise ValueError("Enter a prompt and an English answer of 1–8 words. Spell out numbers.")
    return prompt, " ".join(words)


WHISPER_DIR = Path(__file__).parent / "models/sherpa-onnx-whisper-base.en"
_whisper_lock = Lock()


@lru_cache(maxsize=1)
def whisper_model():
    from sherpa_onnx import OfflineRecognizer
    return OfflineRecognizer.from_whisper(
        encoder=str(WHISPER_DIR / "base.en-encoder.int8.onnx"),
        decoder=str(WHISPER_DIR / "base.en-decoder.int8.onnx"),
        tokens=str(WHISPER_DIR / "base.en-tokens.txt"), num_threads=2)


def whisper_transcript(audio):
    with _whisper_lock:
        model = whisper_model()
        stream = model.create_stream()
        stream.accept_waveform(RATE, audio)
        model.decode_stream(stream)
        return " ".join(re.findall(r"[a-z]+(?:'[a-z]+)?", stream.result.text.lower().replace("’", "'")))


@lru_cache(maxsize=1)
def vosk_model():
    from vosk import Model, SetLogLevel
    SetLogLevel(-1)
    return Model(str(Path(__file__).parent / "models/vosk-model-small-en-us-0.15"))


def check_answer(audio, expected, *, allow_whisper=True):
    from vosk import KaldiRecognizer
    recognizer = KaldiRecognizer(vosk_model(), RATE)
    audio = audio - np.mean(audio)
    gain = min(64, 0.5 / max(float(np.percentile(np.abs(audio), 99)), 0.0001))
    pcm = (np.clip(audio * gain, -1, 1) * 32767).astype("<i2").tobytes()
    # Decode the complete clip with a short margin around words at its edges.
    recognizer.SetMaxAlternatives(3)
    margin = bytes(RATE // 2)
    recognizer.AcceptWaveform(margin + pcm + margin)
    choices = json.loads(recognizer.FinalResult()).get("alternatives", [])
    heard = choices[0].get("text", "") if choices else ""
    for choice in choices:
        text = choice.get("text", "").strip()
        if text == expected and (text == heard or (
                " " not in expected and choices[0]["confidence"] - choice["confidence"] <= 2.0)):
            return
    # These two spellings are indistinguishable in speech.
    if heard and heard.split() and ["blue" if w == "blew" else w for w in heard.split()] == [
            "blue" if w == "blew" else w for w in expected.split()]:
        return
    if allow_whisper and WHISPER_DIR.is_dir() and float(np.max(np.abs(audio))) > 0.00015:
        transcript = whisper_transcript(np.clip(audio * gain, -1, 1))
        if transcript == expected:
            return
        heard = transcript or heard
    if not heard:
        raise ValueError("No clear words detected. Start recording, say the phrase, then stop.")
    raise ValueError(f'Heard “{heard}”. Record your phrase again.')


def decode_phrase(audio):
    from vosk import KaldiRecognizer
    centered = audio - np.mean(audio)
    scale = min(64, .5 / max(float(np.percentile(np.abs(centered), 99)), .0001))
    normalized = np.clip(centered * scale, -1, 1)
    pcm = (normalized * 32767).astype("<i2").tobytes()
    decoder = KaldiRecognizer(vosk_model(), RATE)
    decoder.AcceptWaveform(bytes(8000) + pcm + bytes(8000))
    yield "vosk", json.loads(decoder.FinalResult()).get("text", "").strip()
    if WHISPER_DIR.is_dir():
        yield "whisper", whisper_transcript(normalized)


def phrase_signature(audio):
    return {model: words for model, words in decode_phrase(audio)
            if words and len(words.split()) <= 12}


class Profiles(SpeakerVerifier):
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "voice.db"
        key_path = directory / "pin.key"
        if not key_path.is_file():
            key_path.write_bytes(Fernet.generate_key())
        self._cipher = Fernet(key_path.read_bytes().strip())
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS profiles "
                       "(name TEXT PRIMARY KEY COLLATE NOCASE, salt BLOB NOT NULL, "
                       "pin BLOB NOT NULL, voice BLOB NOT NULL, sample_wav BLOB)")
            db.execute("CREATE TABLE IF NOT EXISTS board_pins "
                       "(name TEXT PRIMARY KEY COLLATE NOCASE, token BLOB NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS challenges "
                       "(name TEXT PRIMARY KEY COLLATE NOCASE, prompt TEXT, answer TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS pronunciation "
                       "(name TEXT PRIMARY KEY COLLATE NOCASE, phrase TEXT, samples BLOB)")
            db.execute("CREATE TABLE IF NOT EXISTS ordering "
                       "(name TEXT PRIMARY KEY COLLATE NOCASE, pos INTEGER)")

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
                db.execute("DELETE FROM board_pins WHERE name=?", (name,))
                db.execute("DELETE FROM pronunciation WHERE name=?", (name,))
                db.execute("DELETE FROM challenges WHERE name=?", (name,))
            db.execute("DELETE FROM ordering")
            db.executemany("INSERT INTO ordering VALUES (?,?)", ((name, i) for i, name in enumerate(ordered)))

    def names(self):
        with closing(sqlite3.connect(self.path)) as db:
            return [row[0] for row in db.execute(
                "SELECT p.name FROM profiles p LEFT JOIN ordering o ON p.name=o.name "
                "ORDER BY o.pos IS NULL,o.pos,p.name")]

    @staticmethod
    def wav_bytes(audio):
        sample = io.BytesIO()
        with wave.open(sample, "wb") as wav:
            wav.setparams((1, 2, RATE, 0, "NONE", ""))
            wav.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
        return sample.getvalue()

    def learn_samples(self, audio, repeat):
        first, second = self.embedding(audio), self.embedding(repeat)
        if first @ second < THRESHOLD:
            raise ValueError("The speakers did not match. Record both samples again.")
        voice = first + second
        signatures = [phrase_signature(clip) for clip in (audio, repeat)]
        if not all(any(item.values()) for item in signatures):
            raise ValueError("One recording had no recognizable speech. Try both recordings again.")
        return voice / np.linalg.norm(voice), json.dumps(signatures).encode("utf8")

    def personal_check(self, name, audio, expected):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT t.samples FROM profiles p LEFT JOIN pronunciation t "
                             "ON t.name=p.name AND t.phrase=? WHERE p.name=?", (expected, name)).fetchone()
        if not row or not row[0]:
            return check_answer(audio, expected)
        signatures = json.loads(row[0])
        for model, words in decode_phrase(audio):
            if words and any(item.get(model) == words for item in signatures):
                return
        raise ValueError("Phrase did not match either saved pronunciation. Try again.")

    def replace_phrase_sample(self, name, prompt, answer, audio, repeat=None):
        prompt, answer = challenge(prompt, answer)
        if repeat is None:
            check_answer(audio, answer)
            voice, templates = self.embedding(audio), None
        else:
            voice, templates = self.learn_samples(audio, repeat)
        sample = self.wav_bytes(audio)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT voice FROM profiles WHERE name=?", (name,)).fetchone()
            if not row or float(np.frombuffer(row[0], dtype=np.float32) @ voice) < THRESHOLD:
                raise ValueError("Voice didn’t match the enrolled speaker.")
            db.execute("DELETE FROM pronunciation WHERE name=?", (name,))
            if templates:
                db.execute("INSERT INTO pronunciation VALUES (?,?,?)", (name, answer, templates))
            db.execute("UPDATE profiles SET voice=?, sample_wav=? WHERE name=?",
                       (voice.tobytes(), sample, name))
            db.execute("INSERT OR REPLACE INTO challenges VALUES (?,?,?)", (name, prompt, answer))

    def create(self, name, pin, audio, prompt, answer, repeat=None):
        name = name.strip()
        if not name or len(name) > 48:
            raise ValueError("Enter a profile name (1–48 characters).")
        pin = validate_pin(pin)
        voice, templates = self.learn_samples(audio, repeat) if repeat is not None else (self.embedding(audio), None)
        sample = self.wav_bytes(audio)
        salt = os.urandom(16)
        encrypted_pin = self._cipher.encrypt(pin.encode("ascii"))
        with closing(sqlite3.connect(self.path)) as db, db:
            try:
                db.execute("INSERT INTO profiles VALUES (?, ?, ?, ?, ?)",
                           (name, salt, pin_hash(pin, salt), voice.tobytes(), sample))
                db.execute("INSERT OR REPLACE INTO board_pins VALUES (?, ?)",
                           (name, encrypted_pin))
                if templates:
                    db.execute("INSERT INTO pronunciation VALUES (?,?,?)", (name, answer, templates))
                db.execute("INSERT OR REPLACE INTO challenges VALUES (?,?,?)", (name, prompt, answer))
            except sqlite3.IntegrityError as exc:
                raise ValueError("That profile name is taken.") from exc

    def change_pin(self, name: str, pin: str) -> None:
        """Update a profile's 4..8 digit base-4 PIN for both local and FPGA verification."""
        pin = validate_pin(pin)
        salt = os.urandom(16)
        encrypted_pin = self._cipher.encrypt(pin.encode("ascii"))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT name FROM profiles WHERE name=?", (name,)).fetchone()
            if not row:
                raise ValueError("Profile no longer exists.")
            canonical = row[0]
            db.execute("UPDATE profiles SET salt=?, pin=? WHERE name=?",
                       (salt, pin_hash(pin, salt), canonical))
            db.execute("INSERT OR REPLACE INTO board_pins VALUES (?, ?)",
                       (canonical, encrypted_pin))

    def get_pin(self, name: str) -> str | None:
        """Return the decrypted 4..8 digit base-4 PIN for programming the FPGA register."""
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT token FROM board_pins WHERE name=?", (name,)).fetchone()
        if not row:
            return None
        try:
            pin = self._cipher.decrypt(row[0]).decode("ascii")
            return validate_pin(pin)
        except (InvalidToken, UnicodeDecodeError, ValueError):
            return None

    def check_pin(self, name, pin):
        """Validate the software keypad PIN when running without the FPGA connected."""
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT salt,pin FROM profiles WHERE name=?", (name,)).fetchone()
        if not row or not hmac.compare_digest(row[1], pin_hash(pin, row[0])):
            raise ValueError("Incorrect PIN.")
        # Backfill board_pins automatically for pre-existing 4..8 digit profiles on successful sign-in.
        if re.fullmatch(r"[0-3]{4,8}", pin) and self.get_pin(name) is None:
            encrypted_pin = self._cipher.encrypt(pin.encode("ascii"))
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("INSERT OR REPLACE INTO board_pins VALUES (?, ?)", (name, encrypted_pin))

    def verify_voice(self, name, audio):
        """Return the speaker and enrolled-phrase decision independently of PIN input."""
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT p.voice,c.answer FROM profiles p LEFT JOIN challenges c "
                             "ON p.name=c.name WHERE p.name=?", (name,)).fetchone()
        if row is None:
            return VoiceResult(False, reason="Profile no longer exists.")
        if not row[1]:
            return VoiceResult(False, reason="Set a spoken answer in Profiles → Edit first.")
        try:
            speaker = self.verify_speaker(np.frombuffer(row[0], dtype=np.float32), audio)
        except ValueError as exc:
            return VoiceResult(False, reason=str(exc))
        if not speaker.passed:
            return VoiceResult(False, speaker.similarity, "Voice didn’t match.")
        try:
            self.personal_check(name, audio, row[1])
        except ValueError as exc:
            return VoiceResult(False, speaker.similarity, str(exc))
        return VoiceResult(True, speaker.similarity)
