"""Offline audio preprocessing, neural denoising, Silero VAD, and speaker verification."""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from threading import Lock

import numpy as np
import sherpa_onnx

try:
    import webrtcvad
except ImportError:  # Optional fallback when silero_vad.onnx is missing
    webrtcvad = None

RATE = 16000
THRESHOLD = 0.50
SINGLE_MODEL_THRESHOLD = 0.50
ENSEMBLE_THRESHOLD = 0.55
MODEL_FLOOR = 0.45
MODEL_WEIGHTS = {"campplus": 0.45, "titanet": 0.55}

MODELS_DIR = Path(__file__).parent / "models"
MODEL = MODELS_DIR / "3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"
CAMPPLUS_MODEL = MODEL
TITANET_MODEL = MODELS_DIR / "nemo_en_titanet_large.onnx"
SILERO_VAD_MODEL = MODELS_DIR / "silero_vad.onnx"
GTCRN_MODEL = MODELS_DIR / "gtcrn_simple.onnx"

_VAD_PAD_SAMPLES = int(0.15 * RATE)
_MIN_SPEECH_SAMPLES = int(0.45 * RATE)


@dataclass(frozen=True)
class SpeakerResult:
    passed: bool
    similarity: float
    per_model: dict[str, float] = field(default_factory=dict)
    speech_seconds: float = 0.0
    snr_db: float | None = None


def high_pass_filter(audio: np.ndarray, cutoff_hz: float = 80.0, sample_rate: int = RATE) -> np.ndarray:
    """Zero-phase 2nd-order Butterworth-style high-pass filter using pure NumPy FFT."""
    signal = np.asarray(audio, dtype=np.float32).reshape(-1)
    if signal.size < 32 or cutoff_hz <= 0:
        return signal
    centered = signal - float(np.mean(signal))
    freqs = np.fft.rfftfreq(centered.size, d=1.0 / sample_rate)
    response = np.zeros_like(freqs, dtype=np.float64)
    nonzero = freqs > 0
    response[nonzero] = 1.0 / np.sqrt(1.0 + (cutoff_hz / freqs[nonzero]) ** 4)
    filtered = np.fft.irfft(np.fft.rfft(centered.astype(np.float64)) * response, n=centered.size)
    return filtered.astype(np.float32)


def _merge_intervals(intervals: list[tuple[int, int]], total_len: int, pad: int = _VAD_PAD_SAMPLES) -> list[tuple[int, int]]:
    if not intervals or total_len <= 0:
        return []
    padded = sorted((max(0, s - pad), min(total_len, e + pad)) for s, e in intervals if e > s)
    if not padded:
        return []
    merged: list[tuple[int, int]] = [padded[0]]
    for start, end in padded[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def _webrtcvad_intervals(audio: np.ndarray) -> list[tuple[int, int]]:
    if webrtcvad is None:
        return []
    frame_len = 320  # 20 ms at 16 kHz
    peak = max(float(np.percentile(np.abs(audio), 99)), 1e-4)
    scaled = np.clip(audio * min(64.0, 0.5 / peak), -1.0, 1.0)
    pcm = (scaled * 32767.0).astype("<i2")
    n_frames = len(pcm) // frame_len
    if n_frames == 0:
        return []
    vad = webrtcvad.Vad(2)
    intervals: list[tuple[int, int]] = []
    in_speech = False
    seg_start = 0
    for idx in range(n_frames):
        chunk = pcm[idx * frame_len : (idx + 1) * frame_len]
        active = vad.is_speech(chunk.tobytes(), RATE)
        if active and not in_speech:
            in_speech = True
            seg_start = idx * frame_len
        elif not active and in_speech:
            in_speech = False
            intervals.append((seg_start, idx * frame_len))
    if in_speech:
        intervals.append((seg_start, n_frames * frame_len))
    return intervals


def _energy_intervals(audio: np.ndarray) -> list[tuple[int, int]]:
    frame_len = 320
    n_frames = len(audio) // frame_len
    if n_frames == 0:
        return []
    frames = audio[: n_frames * frame_len].reshape(n_frames, frame_len)
    rms = np.sqrt(np.mean(frames * frames, axis=1))
    noise_floor = float(np.percentile(rms, 20))
    threshold = max(0.008, noise_floor * 2.5)
    intervals: list[tuple[int, int]] = []
    in_speech = False
    seg_start = 0
    for idx, energy in enumerate(rms):
        active = energy >= threshold
        if active and not in_speech:
            in_speech = True
            seg_start = idx * frame_len
        elif not active and in_speech:
            in_speech = False
            intervals.append((seg_start, idx * frame_len))
    if in_speech:
        intervals.append((seg_start, n_frames * frame_len))
    return intervals


def _estimate_snr_db(audio: np.ndarray, intervals: list[tuple[int, int]]) -> float | None:
    mask = np.zeros(len(audio), dtype=bool)
    for start, end in intervals:
        mask[start:end] = True
    speech = audio[mask]
    nonspeech = audio[~mask]
    if speech.size < 800 or nonspeech.size < 1600:
        return None
    speech_rms = float(np.sqrt(np.mean(speech * speech)))
    noise_rms = float(np.sqrt(np.mean(nonspeech * nonspeech)))
    if speech_rms <= 1e-7:
        return None
    snr = 20.0 * np.log10(speech_rms / max(noise_rms, 1e-6))
    return float(np.clip(snr, -10.0, 60.0))


def preprocess_audio(
    audio: np.ndarray,
    denoiser=None,
    vad_trim=None,
) -> tuple[np.ndarray, float, float | None]:
    """Clean, denoise, VAD-trim, and loudness-normalize 16 kHz mono float32 audio."""
    signal = np.asarray(audio, dtype=np.float32).reshape(-1)
    if signal.size < _MIN_SPEECH_SAMPLES:
        raise ValueError("Recording is too short. Say your phrase clearly for at least half a second.")

    signal = high_pass_filter(signal, cutoff_hz=80.0, sample_rate=RATE)
    level = float(np.percentile(np.abs(signal), 99))
    if level < 0.00015:
        raise ValueError(
            "Almost no input reached the app. Check the mic selection, mute key, "
            "and Windows Settings → System → Sound → Input volume."
        )
    if float(np.mean(np.abs(signal) >= 0.995)) > 0.02:
        raise ValueError("Microphone input is clipping heavily. Move slightly back or lower mic volume.")

    cleaned = np.asarray(denoiser(signal), dtype=np.float32).reshape(-1) if denoiser is not None else signal
    if cleaned.size != signal.size:
        cleaned = cleaned[: signal.size] if cleaned.size > signal.size else signal

    raw_intervals = vad_trim(cleaned) if vad_trim is not None else _webrtcvad_intervals(cleaned)
    if not raw_intervals and vad_trim is None:
        raw_intervals = _energy_intervals(cleaned)

    intervals = _merge_intervals(raw_intervals, cleaned.size)
    if not intervals:
        raise ValueError(
            "Input detected, but too little clear speech. Say your phrase clearly while recording."
        )

    trimmed = np.concatenate([cleaned[s:e] for s, e in intervals]).astype(np.float32, copy=False)
    speech_seconds = float(trimmed.size) / RATE
    if trimmed.size < _MIN_SPEECH_SAMPLES:
        raise ValueError(
            "Input detected, but too little clear speech. Say your phrase clearly while recording."
        )

    snr_db = _estimate_snr_db(signal, intervals)
    rms = float(np.sqrt(np.mean(trimmed * trimmed)))
    if rms > 1e-6:
        gain = min(40.0, 0.10 / rms)
        trimmed = np.clip(trimmed * gain, -1.0, 1.0).astype(np.float32)
    return trimmed, speech_seconds, snr_db


def _l2_normalize(vector: np.ndarray) -> np.ndarray:
    arr = np.asarray(vector, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(arr))
    if not np.isfinite(norm) or norm == 0.0:
        raise ValueError("Could not measure your voice. Try recording again.")
    return (arr / norm).astype(np.float32)


class SpeakerVerifier:
    threshold = ENSEMBLE_THRESHOLD

    def __init__(self):
        self._lock = Lock()

    @staticmethod
    def active_models() -> list[str]:
        models: list[str] = []
        if CAMPPLUS_MODEL.is_file():
            models.append("campplus")
        if TITANET_MODEL.is_file():
            models.append("titanet")
        return models or ["campplus"]

    @cached_property
    def extractors(self) -> dict[str, sherpa_onnx.SpeakerEmbeddingExtractor]:
        loaded: dict[str, sherpa_onnx.SpeakerEmbeddingExtractor] = {}
        if CAMPPLUS_MODEL.is_file() or not TITANET_MODEL.is_file():
            cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(CAMPPLUS_MODEL), num_threads=4)
            loaded["campplus"] = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
        if TITANET_MODEL.is_file():
            cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(TITANET_MODEL), num_threads=4)
            loaded["titanet"] = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
        return loaded

    @cached_property
    def model(self):
        """Backward-compatible single extractor accessor (CAM++)."""
        return self.extractors["campplus"]

    @cached_property
    def _denoiser(self):
        if not GTCRN_MODEL.is_file():
            return None
        cfg = sherpa_onnx.OfflineSpeechDenoiserConfig(
            model=sherpa_onnx.OfflineSpeechDenoiserModelConfig(
                gtcrn=sherpa_onnx.OfflineSpeechDenoiserGtcrnModelConfig(model=str(GTCRN_MODEL)),
                num_threads=2,
                provider="cpu",
            )
        )
        return sherpa_onnx.OfflineSpeechDenoiser(cfg)

    @cached_property
    def _silero_vad(self):
        if not SILERO_VAD_MODEL.is_file():
            return None
        cfg = sherpa_onnx.VadModelConfig(
            silero_vad=sherpa_onnx.SileroVadModelConfig(
                model=str(SILERO_VAD_MODEL),
                threshold=0.45,
                min_silence_duration=0.25,
                min_speech_duration=0.20,
                window_size=512,
                max_speech_duration=15.0,
            ),
            sample_rate=RATE,
            num_threads=1,
            provider="cpu",
        )
        return sherpa_onnx.VoiceActivityDetector(cfg, buffer_size_in_seconds=30)

    def _denoise_clip(self, audio: np.ndarray) -> np.ndarray:
        denoiser = self._denoiser
        if denoiser is None:
            return audio
        with self._lock:
            result = denoiser.run(np.ascontiguousarray(audio, dtype=np.float32), RATE)
        return np.asarray(result.samples, dtype=np.float32)

    def _vad_intervals(self, audio: np.ndarray) -> list[tuple[int, int]]:
        vad = self._silero_vad
        if vad is None:
            intervals = _webrtcvad_intervals(audio)
            return intervals or _energy_intervals(audio)
        window = 512
        segments: list[tuple[int, int]] = []
        with self._lock:
            vad.reset()
            for offset in range(0, len(audio), window):
                chunk = audio[offset : offset + window]
                if len(chunk) < window:
                    padded = np.zeros(window, dtype=np.float32)
                    padded[: len(chunk)] = chunk
                    chunk = padded
                vad.accept_waveform(chunk)
            vad.flush()
            while not vad.empty():
                seg = vad.front
                start = int(seg.start)
                end = start + len(seg.samples)
                segments.append((start, end))
                vad.pop()
        if not segments:
            # Fallback to webrtcvad if Silero returns empty on brief edge speech.
            return _webrtcvad_intervals(audio)
        return segments

    def preprocess(self, audio: np.ndarray) -> tuple[np.ndarray, float, float | None]:
        return preprocess_audio(audio, denoiser=self._denoise_clip, vad_trim=self._vad_intervals)

    def extract_embeddings(
        self, audio: np.ndarray
    ) -> tuple[dict[str, np.ndarray], np.ndarray, float, float | None]:
        """Preprocess once and extract L2-normalized embeddings for all active speaker models."""
        cleaned, speech_seconds, snr_db = self.preprocess(audio)
        embeddings: dict[str, np.ndarray] = {}
        with self._lock:
            for name, extractor in self.extractors.items():
                stream = extractor.create_stream()
                stream.accept_waveform(RATE, cleaned)
                stream.input_finished()
                if not extractor.is_ready(stream):
                    raise ValueError("More speech is needed. Try recording your phrase again.")
                embeddings[name] = _l2_normalize(extractor.compute(stream))
        return embeddings, cleaned, speech_seconds, snr_db

    def embedding(self, audio: np.ndarray) -> np.ndarray:
        """Return the primary (CAM++) speaker embedding for backward compatibility."""
        vectors, _, _, _ = self.extract_embeddings(audio)
        return vectors.get("campplus") or next(iter(vectors.values()))

    @staticmethod
    def score_embeddings(
        enrolled_by_model: dict[str, list[np.ndarray]],
        trial_by_model: dict[str, np.ndarray],
        speech_seconds: float = 0.0,
        snr_db: float | None = None,
    ) -> SpeakerResult:
        """Score trial embeddings against enrolled multi-sample banks using centroid + best match."""
        per_model: dict[str, float] = {}
        for model_name, trial in trial_by_model.items():
            samples = enrolled_by_model.get(model_name)
            if not samples:
                continue
            trial_vec = _l2_normalize(trial)
            norm_samples = [_l2_normalize(s) for s in samples]
            centroid = _l2_normalize(np.sum(norm_samples, axis=0))
            centroid_score = float(centroid @ trial_vec)
            best_score = max(float(s @ trial_vec) for s in norm_samples)
            per_model[model_name] = 0.65 * centroid_score + 0.35 * best_score

        if not per_model:
            raise ValueError("No compatible speaker embeddings found for this profile.")

        if len(per_model) >= 2:
            total_w = sum(MODEL_WEIGHTS.get(k, 1.0) for k in per_model)
            fused = sum(MODEL_WEIGHTS.get(k, 1.0) * v for k, v in per_model.items()) / total_w
            passed = (fused >= ENSEMBLE_THRESHOLD) and all(v >= MODEL_FLOOR for v in per_model.values())
        else:
            fused = next(iter(per_model.values()))
            passed = fused >= SINGLE_MODEL_THRESHOLD

        return SpeakerResult(
            passed=passed,
            similarity=float(fused),
            per_model={k: float(v) for k, v in per_model.items()},
            speech_seconds=speech_seconds,
            snr_db=snr_db,
        )

    def verify_speaker(self, reference, audio: np.ndarray) -> SpeakerResult:
        """Compare enrolled embedding(s) with 16 kHz mono float32 audio."""
        trial_by_model, _, speech_seconds, snr_db = self.extract_embeddings(audio)
        if isinstance(reference, dict):
            enrolled = reference
        else:
            enrolled = {"campplus": [np.asarray(reference, dtype=np.float32)]}
        return self.score_embeddings(enrolled, trial_by_model, speech_seconds=speech_seconds, snr_db=snr_db)
