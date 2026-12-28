"""Offline speaker verification."""
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import numpy as np
import sherpa_onnx
import webrtcvad

RATE = 16000
THRESHOLD = 0.50
MODEL = Path(__file__).parent / "models/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"


@dataclass(frozen=True)
class SpeakerResult:
    passed: bool
    similarity: float


class SpeakerVerifier:
    threshold = THRESHOLD

    def verify_speaker(self, reference, audio):
        """Compare an enrolled embedding with 16 kHz mono float32 audio."""
        similarity = float(reference @ self.embedding(audio))
        return SpeakerResult(similarity >= THRESHOLD, similarity)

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
        if sum(vad.is_speech(block.tobytes(), RATE) for block in blocks) < 10:
            raise ValueError("Input detected, but too little clear speech. Say your phrase clearly "
                             "while the input meter is moving.")
        stream = self.model.create_stream()
        stream.accept_waveform(RATE, audio)
        stream.input_finished()
        if not self.model.is_ready(stream):
            raise ValueError("More speech is needed. Try recording your phrase again.")
        vector = np.asarray(self.model.compute(stream), dtype=np.float32)
        norm = np.linalg.norm(vector)
        if not np.isfinite(norm) or norm == 0:
            raise ValueError("Could not measure your voice. Try recording again.")
        return vector / norm
