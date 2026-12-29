"""Local named profiles, Whisper phrase verification, and multi-sample speaker store."""
from contextlib import closing
from dataclasses import dataclass, field
from difflib import SequenceMatcher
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

from engine import (
    MODELS_DIR,
    RATE,
    SpeakerVerifier,
    _l2_normalize,
)

MAX_VOICE_SAMPLES = 5

WHISPER_SMALL_DIR = MODELS_DIR / "sherpa-onnx-whisper-small.en"
WHISPER_BASE_DIR = MODELS_DIR / "sherpa-onnx-whisper-base.en"
WHISPER_DIR = WHISPER_SMALL_DIR if WHISPER_SMALL_DIR.is_dir() else WHISPER_BASE_DIR
VOSK_DIR = MODELS_DIR / "vosk-model-small-en-us-0.15"

_whisper_lock = Lock()

_CONTRACTIONS = {
    "don't": "do not",
    "can't": "can not",
    "won't": "will not",
    "it's": "it is",
    "i'm": "i am",
    "that's": "that is",
    "we're": "we are",
    "they're": "they are",
    "there's": "there is",
    "what's": "what is",
    "didn't": "did not",
    "isn't": "is not",
    "aren't": "are not",
}

_HOMOPHONES = {
    "blew": "blue",
    "two": "to",
    "too": "to",
    "four": "for",
    "won": "one",
    "sea": "see",
    "knight": "night",
    "sun": "son",
    "write": "right",
    "no": "know",
    "their": "there",
    "hear": "here",
    "wear": "where",
}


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
    model_scores: dict[str, float] = field(default_factory=dict)
    transcript: str | None = None
    speech_seconds: float = 0.0
    snr_db: float | None = None


def challenge(prompt, answer):
    prompt = prompt.strip()
    words = answer.lower().strip().split()
    if not 1 <= len(prompt) <= 100 or not 1 <= len(words) <= 8 or not all(
            re.fullmatch(r"[a-z]+(?:'[a-z]+)?", w) for w in words):
        raise ValueError("Enter a prompt and an English answer of 1–8 words. Spell out numbers.")
    return prompt, " ".join(words)


def normalize_spoken_text(text: str) -> str:
    """Normalize ASR transcript or target phrase for accent/homophone-tolerant matching."""
    cleaned = (text or "").lower().replace("’", "'").strip()
    raw_tokens = re.findall(r"[a-z]+(?:'[a-z]+)?", cleaned)
    words: list[str] = []
    for token in raw_tokens:
        expanded = _CONTRACTIONS.get(token, token)
        for part in expanded.split():
            part = part.replace("'", "")
            words.append(_HOMOPHONES.get(part, part))
    return " ".join(words)


def phrases_match(heard: str, target: str) -> bool:
    """Compare a recognized phrase against a target phrase with gentle fuzzy tolerance."""
    norm_heard = normalize_spoken_text(heard)
    norm_target = normalize_spoken_text(target)
    if not norm_heard or not norm_target:
        return False
    if norm_heard == norm_target:
        return True

    h_words = norm_heard.split()
    t_words = norm_target.split()
    if len(h_words) != len(t_words):
        return False

    if len(t_words) == 1:
        hw, tw = h_words[0], t_words[0]
        if hw + "s" == tw or tw + "s" == hw:
            return True
        return SequenceMatcher(None, hw, tw).ratio() >= 0.85

    overall = SequenceMatcher(None, norm_heard, norm_target).ratio()
    if overall < 0.84:
        return False
    return all(SequenceMatcher(None, hw, tw).ratio() >= 0.72 for hw, tw in zip(h_words, t_words))


def _resolve_whisper_files() -> tuple[Path, Path, Path] | None:
    small_enc = WHISPER_SMALL_DIR / "small.en-encoder.int8.onnx"
    small_dec = WHISPER_SMALL_DIR / "small.en-decoder.int8.onnx"
    small_tok = WHISPER_SMALL_DIR / "small.en-tokens.txt"
    if small_enc.is_file() and small_dec.is_file() and small_tok.is_file():
        return small_enc, small_dec, small_tok

    if WHISPER_BASE_DIR.is_dir():
        tok = WHISPER_BASE_DIR / "base.en-tokens.txt"
        fp32_enc = WHISPER_BASE_DIR / "base.en-encoder.onnx"
        fp32_dec = WHISPER_BASE_DIR / "base.en-decoder.onnx"
        if fp32_enc.is_file() and fp32_dec.is_file() and tok.is_file():
            return fp32_enc, fp32_dec, tok
        int8_enc = WHISPER_BASE_DIR / "base.en-encoder.int8.onnx"
        int8_dec = WHISPER_BASE_DIR / "base.en-decoder.int8.onnx"
        if int8_enc.is_file() and int8_dec.is_file() and tok.is_file():
            return int8_enc, int8_dec, tok
    return None


def _whisper_available() -> bool:
    return _resolve_whisper_files() is not None


@lru_cache(maxsize=1)
def whisper_model():
    from sherpa_onnx import OfflineRecognizer

    files = _resolve_whisper_files()
    if files is None:
        raise RuntimeError("No Whisper ONNX model found in voice/models. Run Setup Door Lock.bat.")
    encoder, decoder, tokens = files
    return OfflineRecognizer.from_whisper(
        encoder=str(encoder),
        decoder=str(decoder),
        tokens=str(tokens),
        num_threads=4,
    )


def whisper_transcript(audio: np.ndarray) -> str:
    padded = np.pad(np.asarray(audio, dtype=np.float32), (RATE // 4, RATE // 4))
    with _whisper_lock:
        model = whisper_model()
        stream = model.create_stream()
        stream.accept_waveform(RATE, padded)
        model.decode_stream(stream)
        raw = stream.result.text.lower().replace("’", "'")
    return " ".join(re.findall(r"[a-z]+(?:'[a-z]+)?", raw))


@lru_cache(maxsize=1)
def vosk_model():
    from vosk import Model, SetLogLevel
    SetLogLevel(-1)
    return Model(str(VOSK_DIR))


def _vosk_transcript(audio: np.ndarray) -> tuple[str, list[str]]:
    from vosk import KaldiRecognizer

    centered = audio - np.mean(audio)
    gain = min(64, 0.5 / max(float(np.percentile(np.abs(centered), 99)), 0.0001))
    pcm = (np.clip(centered * gain, -1, 1) * 32767).astype("<i2").tobytes()
    recognizer = KaldiRecognizer(vosk_model(), RATE)
    recognizer.SetMaxAlternatives(3)
    margin = bytes(RATE // 2)
    recognizer.AcceptWaveform(margin + pcm + margin)
    choices = json.loads(recognizer.FinalResult()).get("alternatives", [])
    alts = [c.get("text", "").strip() for c in choices if c.get("text", "").strip()]
    return (alts[0] if alts else ""), alts


def check_answer(audio, expected, *, allow_whisper=True):
    if allow_whisper and _whisper_available():
        transcript = whisper_transcript(audio)
        if phrases_match(transcript, expected):
            return
        if not transcript:
            raise ValueError("No clear words detected. Start recording, say the phrase, then stop.")
        raise ValueError(f'Heard “{transcript}”. Record your phrase again.')

    if VOSK_DIR.is_dir():
        heard, alts = _vosk_transcript(audio)
        for text in alts:
            if phrases_match(text, expected):
                return
        if not heard:
            raise ValueError("No clear words detected. Start recording, say the phrase, then stop.")
        raise ValueError(f'Heard “{heard}”. Record your phrase again.')

    raise RuntimeError("No speech recognition model available. Run Setup Door Lock.bat.")


def decode_phrase(audio, *, is_cleaned: bool = False):
    signal = np.asarray(audio, dtype=np.float32)
    if not is_cleaned:
        centered = signal - np.mean(signal)
        scale = min(64, 0.5 / max(float(np.percentile(np.abs(centered), 99)), 0.0001))
        signal = np.clip(centered * scale, -1, 1).astype(np.float32)

    if _whisper_available():
        yield "whisper", whisper_transcript(signal)
        return

    if VOSK_DIR.is_dir():
        heard, _ = _vosk_transcript(signal)
        yield "vosk", heard


def phrase_signature(audio, *, is_cleaned: bool = False):
    return {
        model: words
        for model, words in decode_phrase(audio, is_cleaned=is_cleaned)
        if words and len(words.split()) <= 12
    }


class Profiles(SpeakerVerifier):
    def __init__(self, directory):
        super().__init__()
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "voice.db"
        key_path = directory / "pin.key"
        if not key_path.is_file():
            key_path.write_bytes(Fernet.generate_key())
        self._cipher = Fernet(key_path.read_bytes().strip())
        self._pending_vectors: dict[str, list[np.ndarray]] | None = None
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
            db.execute("CREATE TABLE IF NOT EXISTS voice_embeddings "
                       "(name TEXT NOT NULL COLLATE NOCASE, model TEXT NOT NULL, "
                       "sample_idx INTEGER NOT NULL, vector BLOB NOT NULL, "
                       "PRIMARY KEY (name, model, sample_idx))")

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
                db.execute("DELETE FROM voice_embeddings WHERE name=?", (name,))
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

    @staticmethod
    def _wav_to_float32(wav_blob: bytes) -> np.ndarray | None:
        if not wav_blob:
            return None
        try:
            with wave.open(io.BytesIO(wav_blob), "rb") as src:
                if (src.getnchannels(), src.getsampwidth(), src.getframerate()) != (1, 2, RATE):
                    return None
                return (np.frombuffer(src.readframes(src.getnframes()), dtype="<i2").astype(np.float32) / 32768.0)
        except wave.Error:
            return None

    def learn_samples(self, audio, repeat):
        first_vecs, first_clean, _, _ = self.extract_embeddings(audio)
        second_vecs, second_clean, _, _ = self.extract_embeddings(repeat)
        enrolled_first = {model: [vec] for model, vec in first_vecs.items()}
        consistency = self.score_embeddings(enrolled_first, second_vecs)
        if not consistency.passed:
            raise ValueError("The speakers did not match. Record both samples again.")

        signatures = [
            phrase_signature(first_clean, is_cleaned=True),
            phrase_signature(second_clean, is_cleaned=True),
        ]
        if not all(any(item.values()) for item in signatures):
            raise ValueError("One recording had no recognizable speech. Try both recordings again.")

        self._pending_vectors = {
            model: [first_vecs[model], second_vecs[model]]
            for model in first_vecs
            if model in second_vecs
        }
        primary_list = self._pending_vectors.get("campplus") or next(iter(self._pending_vectors.values()))
        centroid = _l2_normalize(np.sum(primary_list, axis=0))
        return centroid, json.dumps(signatures).encode("utf8")

    def _store_embeddings(self, db: sqlite3.Connection, name: str, vectors_by_model: dict[str, list[np.ndarray]]) -> None:
        db.execute("DELETE FROM voice_embeddings WHERE name=?", (name,))
        for model, vecs in vectors_by_model.items():
            for idx, vec in enumerate(vecs):
                db.execute(
                    "INSERT INTO voice_embeddings (name, model, sample_idx, vector) VALUES (?, ?, ?, ?)",
                    (name, model, idx, np.asarray(vec, dtype=np.float32).tobytes()),
                )

    def _load_and_backfill_embeddings(
        self,
        name: str,
        legacy_voice: bytes,
        sample_wav: bytes | None,
        db: sqlite3.Connection | None = None,
    ) -> dict[str, list[np.ndarray]]:
        enrolled: dict[str, list[np.ndarray]] = {}
        if db is not None:
            rows = db.execute(
                "SELECT model, vector FROM voice_embeddings WHERE name=? ORDER BY sample_idx",
                (name,),
            ).fetchall()
        else:
            with closing(sqlite3.connect(self.path)) as conn:
                rows = conn.execute(
                    "SELECT model, vector FROM voice_embeddings WHERE name=? ORDER BY sample_idx",
                    (name,),
                ).fetchall()
        for model, blob in rows:
            enrolled.setdefault(model, []).append(_l2_normalize(np.frombuffer(blob, dtype=np.float32)))

        if "campplus" not in enrolled and legacy_voice:
            enrolled["campplus"] = [_l2_normalize(np.frombuffer(legacy_voice, dtype=np.float32))]

        missing = [m for m in self.active_models() if m not in enrolled]
        if missing and sample_wav:
            clip = self._wav_to_float32(sample_wav)
            if clip is not None:
                try:
                    extracted, _, _, _ = self.extract_embeddings(clip)
                    def _insert(target_db):
                        for model in missing:
                            if model in extracted:
                                enrolled[model] = [extracted[model]]
                                target_db.execute(
                                    "INSERT OR IGNORE INTO voice_embeddings (name, model, sample_idx, vector) "
                                    "VALUES (?, ?, 0, ?)",
                                    (name, model, extracted[model].astype(np.float32).tobytes()),
                                )
                    if db is not None:
                        _insert(db)
                    else:
                        with closing(sqlite3.connect(self.path)) as conn, conn:
                            _insert(conn)
                except ValueError:
                    pass
        return enrolled

    def sample_count(self, name: str) -> int:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT COUNT(DISTINCT sample_idx) FROM voice_embeddings WHERE name=?",
                (name,),
            ).fetchone()
            count = int(row[0]) if row else 0
            if count > 0:
                return count
            exists = db.execute("SELECT 1 FROM profiles WHERE name=?", (name,)).fetchone()
            return 1 if exists else 0

    def add_voice_sample(self, name: str, audio: np.ndarray) -> VoiceResult:
        """Add an extra voice sample (e.g., from a phone mic) after confirming identity."""
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT name, voice, sample_wav FROM profiles WHERE name=?",
                (name,),
            ).fetchone()
        if not row:
            raise ValueError("Profile no longer exists.")
        canonical, legacy_voice, sample_wav = row
        current_count = self.sample_count(canonical)
        if current_count >= MAX_VOICE_SAMPLES:
            raise ValueError(f"Maximum of {MAX_VOICE_SAMPLES} voice samples already saved.")

        trial_vecs, _, speech_seconds, snr_db = self.extract_embeddings(audio)
        enrolled = self._load_and_backfill_embeddings(canonical, legacy_voice, sample_wav)
        speaker = self.score_embeddings(enrolled, trial_vecs, speech_seconds=speech_seconds, snr_db=snr_db)
        if not speaker.passed:
            raise ValueError("Voice didn’t match the enrolled speaker.")

        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            max_row = db.execute(
                "SELECT COALESCE(MAX(sample_idx), -1) FROM voice_embeddings WHERE name=?",
                (canonical,),
            ).fetchone()
            next_idx = int(max_row[0]) + 1
            if next_idx == 0 and legacy_voice:
                db.execute(
                    "INSERT OR IGNORE INTO voice_embeddings (name, model, sample_idx, vector) "
                    "VALUES (?, 'campplus', 0, ?)",
                    (canonical, legacy_voice),
                )
                next_idx = 1
            for model, vec in trial_vecs.items():
                db.execute(
                    "INSERT OR REPLACE INTO voice_embeddings (name, model, sample_idx, vector) "
                    "VALUES (?, ?, ?, ?)",
                    (canonical, model, next_idx, vec.astype(np.float32).tobytes()),
                )

        return VoiceResult(
            True,
            speaker.similarity,
            model_scores=speaker.per_model,
            speech_seconds=speaker.speech_seconds,
            snr_db=speaker.snr_db,
        )

    def personal_check(self, name, audio, expected, *, is_cleaned: bool = False) -> str:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT t.samples FROM profiles p LEFT JOIN pronunciation t "
                             "ON t.name=p.name AND t.phrase=? WHERE p.name=?", (expected, name)).fetchone()

        signatures = json.loads(row[0]) if (row and row[0]) else []
        decoded = list(decode_phrase(audio, is_cleaned=is_cleaned))
        heard_primary = next((words for _, words in decoded if words), "")

        for model, words in decoded:
            if not words:
                continue
            if phrases_match(words, expected):
                return words
            for item in signatures:
                saved = item.get(model) or next(iter(item.values()), "")
                if saved and phrases_match(words, saved):
                    return words

        if not heard_primary:
            raise ValueError("No clear words detected. Start recording, say the phrase, then stop.")
        raise ValueError(f'Heard “{heard_primary}”. Phrase did not match “{expected}”.')

    def replace_phrase_sample(self, name, prompt, answer, audio, repeat=None):
        prompt, answer = challenge(prompt, answer)
        self._pending_vectors = None
        if repeat is None:
            check_answer(audio, answer)
            trial_vecs, _, _, _ = self.extract_embeddings(audio)
            voice = trial_vecs.get("campplus") or next(iter(trial_vecs.values()))
            vectors_map = {m: [v] for m, v in trial_vecs.items()}
            templates = None
        else:
            voice, templates = self.learn_samples(audio, repeat)
            vectors_map = self._pending_vectors or {"campplus": [voice]}
        self._pending_vectors = None
        sample = self.wav_bytes(audio)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT name, voice, sample_wav FROM profiles WHERE name=?", (name,)).fetchone()
            if not row:
                raise ValueError("Profile no longer exists.")
            canonical, legacy_voice, prev_wav = row
            enrolled = self._load_and_backfill_embeddings(canonical, legacy_voice, prev_wav, db=db)
            trial_check = {m: vecs[0] for m, vecs in vectors_map.items()}
            if not self.score_embeddings(enrolled, trial_check).passed:
                raise ValueError("Voice didn’t match the enrolled speaker.")
            db.execute("DELETE FROM pronunciation WHERE name=?", (canonical,))
            if templates:
                db.execute("INSERT INTO pronunciation VALUES (?,?,?)", (canonical, answer, templates))
            db.execute("UPDATE profiles SET voice=?, sample_wav=? WHERE name=?",
                       (voice.tobytes(), sample, canonical))
            self._store_embeddings(db, canonical, vectors_map)
            db.execute("INSERT OR REPLACE INTO challenges VALUES (?,?,?)", (canonical, prompt, answer))

    def create(self, name, pin, audio, prompt, answer, repeat=None):
        name = name.strip()
        if not name or len(name) > 48:
            raise ValueError("Enter a profile name (1–48 characters).")
        pin = validate_pin(pin)
        self._pending_vectors = None
        if repeat is not None:
            voice, templates = self.learn_samples(audio, repeat)
            vectors_map = self._pending_vectors or {"campplus": [voice]}
        else:
            trial_vecs, _, _, _ = self.extract_embeddings(audio)
            voice = trial_vecs.get("campplus") or next(iter(trial_vecs.values()))
            vectors_map = {m: [v] for m, v in trial_vecs.items()}
            templates = None
        self._pending_vectors = None

        sample = self.wav_bytes(audio)
        salt = os.urandom(16)
        encrypted_pin = self._cipher.encrypt(pin.encode("ascii"))
        with closing(sqlite3.connect(self.path)) as db, db:
            try:
                db.execute("INSERT INTO profiles VALUES (?, ?, ?, ?, ?)",
                           (name, salt, pin_hash(pin, salt), voice.tobytes(), sample))
                db.execute("INSERT OR REPLACE INTO board_pins VALUES (?, ?)",
                           (name, encrypted_pin))
                self._store_embeddings(db, name, vectors_map)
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
        if re.fullmatch(r"[0-3]{4,8}", pin) and self.get_pin(name) is None:
            encrypted_pin = self._cipher.encrypt(pin.encode("ascii"))
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("INSERT OR REPLACE INTO board_pins VALUES (?, ?)", (name, encrypted_pin))

    def verify_voice(self, name, audio) -> VoiceResult:
        """Verify speaker identity (ensemble) and enrolled phrase, returning full telemetry."""
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT p.name, p.voice, p.sample_wav, c.answer FROM profiles p "
                "LEFT JOIN challenges c ON p.name=c.name WHERE p.name=?",
                (name,),
            ).fetchone()
        if row is None:
            return VoiceResult(False, reason="Profile no longer exists.")
        canonical, legacy_voice, sample_wav, expected_phrase = row
        if not expected_phrase:
            return VoiceResult(False, reason="Set a spoken answer in Profiles → Edit first.")

        try:
            trial_vecs, cleaned, speech_seconds, snr_db = self.extract_embeddings(audio)
        except ValueError as exc:
            return VoiceResult(False, reason=str(exc))

        enrolled = self._load_and_backfill_embeddings(canonical, legacy_voice, sample_wav)
        try:
            speaker = self.score_embeddings(
                enrolled, trial_vecs, speech_seconds=speech_seconds, snr_db=snr_db
            )
        except ValueError as exc:
            return VoiceResult(False, reason=str(exc), speech_seconds=speech_seconds, snr_db=snr_db)

        if not speaker.passed:
            return VoiceResult(
                False,
                speaker.similarity,
                "Voice didn’t match.",
                model_scores=speaker.per_model,
                speech_seconds=speaker.speech_seconds,
                snr_db=speaker.snr_db,
            )

        try:
            transcript = self.personal_check(canonical, cleaned, expected_phrase, is_cleaned=True)
        except ValueError as exc:
            return VoiceResult(
                False,
                speaker.similarity,
                str(exc),
                model_scores=speaker.per_model,
                speech_seconds=speaker.speech_seconds,
                snr_db=speaker.snr_db,
            )

        return VoiceResult(
            True,
            speaker.similarity,
            model_scores=speaker.per_model,
            transcript=transcript,
            speech_seconds=speaker.speech_seconds,
            snr_db=speaker.snr_db,
        )
