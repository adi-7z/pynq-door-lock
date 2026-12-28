"""Fetch only the CAM++ model used by voice/engine.py, or verify a local copy."""
import hashlib
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

NAME = "3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"
URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/" + NAME
SHA256 = "98daf9bcf1c8abf3db374fec4c27a5eda7c58705bb3f180d057b085a72a88bb5"
MODEL = Path(__file__).resolve().parents[1] / "voice" / "models" / NAME


def verify(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    if digest.hexdigest() != SHA256:
        raise ValueError("Unexpected model SHA256. Check the file before replacing it.")


def install():
    if MODEL.exists():
        verify(MODEL)
        return
    MODEL.parent.mkdir(parents=True, exist_ok=True)
    with urlopen(URL, timeout=30) as response:
        with NamedTemporaryFile(dir=MODEL.parent, delete=False) as tmp:
            path = Path(tmp.name)
        try:
            with path.open("wb") as stream:
                for chunk in iter(lambda: response.read(65536), b""):
                    stream.write(chunk)
            verify(path)
            os.replace(path, MODEL)
        finally:
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        install()
    except (OSError, ValueError) as exc:
        raise SystemExit(f"CAM++ unavailable: {exc}") from exc
    print("Verified", MODEL)
