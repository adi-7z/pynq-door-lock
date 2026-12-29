"""Unit tests for audio preprocessing, ensemble scoring, fuzzy matching, and multi-sample backfill."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

if "sherpa_onnx" not in sys.modules:
    try:
        import sherpa_onnx  # noqa: F401
    except ImportError:
        sys.modules["sherpa_onnx"] = SimpleNamespace()

from engine import (
    ENSEMBLE_THRESHOLD,
    MODEL_FLOOR,
    RATE,
    SpeakerVerifier,
    high_pass_filter,
    preprocess_audio,
)
from profiles import (
    MAX_VOICE_SAMPLES,
    Profiles,
    normalize_spoken_text,
    phrases_match,
)


def _tone(freq_hz: float, duration_s: float, amp: float = 0.25) -> np.ndarray:
    t = np.arange(int(RATE * duration_s), dtype=np.float32) / RATE
    return (amp * np.sin(2.0 * np.pi * freq_hz * t)).astype(np.float32)


class TestVoicePipeline(unittest.TestCase):
    def test_high_pass_filter_removes_dc_and_low_hum(self):
        t = np.arange(RATE, dtype=np.float32) / RATE
        hum_plus_voice = (0.35 + 0.30 * np.sin(2 * np.pi * 30 * t) + 0.25 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
        filtered = high_pass_filter(hum_plus_voice, cutoff_hz=80.0, sample_rate=RATE)
        self.assertLess(abs(float(np.mean(filtered))), 1e-4)
        # 30 Hz hum should be heavily attenuated relative to 440 Hz tone.
        spec = np.abs(np.fft.rfft(filtered))
        freqs = np.fft.rfftfreq(filtered.size, 1.0 / RATE)
        hum_mag = float(spec[np.argmin(np.abs(freqs - 30.0))])
        voice_mag = float(spec[np.argmin(np.abs(freqs - 440.0))])
        self.assertLess(hum_mag / voice_mag, 0.20)

    def test_preprocess_trims_silence_and_rejects_bad_clips(self):
        silence = np.zeros(RATE, dtype=np.float32)
        with self.assertRaises(ValueError):
            preprocess_audio(silence)

        short = _tone(300.0, 0.2)
        with self.assertRaises(ValueError):
            preprocess_audio(short)

        # 1.0 s silence + 1.0 s speech + 1.0 s silence -> trimmed to ~1.3 s (with +/-150 ms padding)
        speech_chunk = _tone(350.0, 1.0, amp=0.2)
        noisy_bg = np.random.default_rng(7).normal(0, 0.002, RATE).astype(np.float32)
        full = np.concatenate([noisy_bg, speech_chunk, noisy_bg])
        cleaned, speech_sec, snr_db = preprocess_audio(
            full,
            vad_trim=lambda x: [(RATE, 2 * RATE)],
        )
        self.assertGreater(speech_sec, 1.0)
        self.assertLess(speech_sec, 1.5)
        self.assertIsNotNone(snr_db)
        self.assertGreater(snr_db, 20.0)
        rms = float(np.sqrt(np.mean(cleaned * cleaned)))
        self.assertAlmostEqual(rms, 0.10, delta=0.02)

    def test_ensemble_scoring_and_floor_veto(self):
        def unit(a, b, c=0.0):
            v = np.array([a, b, c], dtype=np.float32)
            return v / np.linalg.norm(v)

        enrolled = {
            "campplus": [unit(1.0, 0.0), unit(0.95, 0.31)],
            "titanet": [unit(1.0, 0.0), unit(0.95, 0.31)],
        }
        # Strong match on both models passes.
        good = SpeakerVerifier.score_embeddings(
            enrolled, {"campplus": unit(0.98, 0.15), "titanet": unit(0.98, 0.15)}, speech_seconds=1.4, snr_db=22.0
        )
        self.assertTrue(good.passed)
        self.assertGreaterEqual(good.similarity, ENSEMBLE_THRESHOLD)
        self.assertEqual(good.speech_seconds, 1.4)
        self.assertEqual(good.snr_db, 22.0)

        # Single-model floor veto: even if one model scores 1.0, if the other is < MODEL_FLOOR (0.45), fail.
        vetoed = SpeakerVerifier.score_embeddings(
            enrolled, {"campplus": unit(0.10, 0.99), "titanet": unit(1.0, 0.0)}
        )
        self.assertLess(vetoed.per_model["campplus"], MODEL_FLOOR)
        self.assertFalse(vetoed.passed)

        # Legacy single-model CAM++ fallback (0.50 cutoff).
        legacy = SpeakerVerifier.score_embeddings({"campplus": [unit(1.0, 0.0)]}, {"campplus": unit(0.60, 0.80)})
        self.assertTrue(legacy.passed)
        self.assertEqual(list(legacy.per_model.keys()), ["campplus"])

    def test_phrase_normalization_and_fuzzy_matching(self):
        self.assertEqual(normalize_spoken_text("It's blew, two!"), "it is blue to")
        self.assertTrue(phrases_match("blew lantern", "blue lantern"))
        self.assertTrue(phrases_match("blue lanterns", "blue lantern"))
        self.assertTrue(phrases_match("silver rivers", "silver river"))
        self.assertTrue(phrases_match("don't open", "do not open"))
        self.assertFalse(phrases_match("red lantern", "blue lantern"))
        self.assertFalse(phrases_match("blue", "blue lantern"))

    def test_multi_sample_backfill_calibration_and_telemetry(self):
        with TemporaryDirectory() as tmp:
            store = Profiles(Path(tmp))
            v_cam_a = np.array([1.0, 0.0, 0.0], dtype=np.float32)
            v_cam_b = np.array([0.96, 0.28, 0.0], dtype=np.float32)
            v_tit_a = np.array([1.0, 0.0, 0.0], dtype=np.float32)
            v_tit_b = np.array([0.96, 0.28, 0.0], dtype=np.float32)
            tone_a = _tone(320.0, 1.0)
            tone_b = _tone(340.0, 1.0)

            seq = iter([
                ({"campplus": v_cam_a, "titanet": v_tit_a}, tone_a, 1.0, 24.0),
                ({"campplus": v_cam_b, "titanet": v_tit_b}, tone_b, 1.1, 23.0),
            ])
            with (
                patch.object(Profiles, "extract_embeddings", side_effect=lambda *_: next(seq)),
                patch("profiles.decode_phrase", side_effect=lambda *_, **__: iter([("whisper", "blue lantern")])),
            ):
                store.create("Amith", "0122", tone_a, "Speak", "blue lantern", tone_b)

            self.assertEqual(store.sample_count("Amith"), 2)

            # Delete titanet rows to simulate an older DB profile, then verify auto-backfill from sample_wav.
            with closing(sqlite3.connect(store.path)) as db, db:
                db.execute("DELETE FROM voice_embeddings WHERE name='Amith' AND model='titanet'")

            call_idx = {"n": 0}

            def mock_extract(_audio):
                call_idx["n"] += 1
                if call_idx["n"] == 1:
                    return ({"campplus": v_cam_a, "titanet": v_tit_a}, tone_a, 1.2, 21.0)
                return ({"campplus": v_cam_a, "titanet": v_tit_a}, tone_a, 1.0, 24.0)

            with (
                patch.object(Profiles, "active_models", return_value=["campplus", "titanet"]),
                patch.object(Profiles, "extract_embeddings", side_effect=mock_extract),
                patch("profiles.decode_phrase", return_value=iter([("whisper", "blew lantern")])),
            ):
                res = store.verify_voice("Amith", tone_a)

            self.assertTrue(res.passed)
            self.assertEqual(res.transcript, "blew lantern")
            self.assertEqual(res.speech_seconds, 1.2)
            self.assertEqual(res.snr_db, 21.0)
            self.assertIn("titanet", res.model_scores)

            # Verify titanet was persisted back into voice_embeddings.
            with closing(sqlite3.connect(store.path)) as db:
                tit_rows = db.execute(
                    "SELECT COUNT(*) FROM voice_embeddings WHERE name='Amith' AND model='titanet'"
                ).fetchone()[0]
            self.assertGreaterEqual(tit_rows, 1)

            # Add extra voice samples up to MAX_VOICE_SAMPLES.
            with (
                patch.object(Profiles, "active_models", return_value=["campplus", "titanet"]),
                patch.object(
                    Profiles,
                    "extract_embeddings",
                    return_value=({"campplus": v_cam_a, "titanet": v_tit_a}, tone_a, 1.0, 20.0),
                ),
            ):
                while store.sample_count("Amith") < MAX_VOICE_SAMPLES:
                    cal = store.add_voice_sample("Amith", tone_a)
                    self.assertTrue(cal.passed)
                with self.assertRaises(ValueError):
                    store.add_voice_sample("Amith", tone_a)


if __name__ == "__main__":
    unittest.main()
