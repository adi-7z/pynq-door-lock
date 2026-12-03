"""Verify one face locally and optionally respond to an FPGA over UART."""

import argparse
import sys
from pathlib import Path

import cv2
import numpy as np
import serial
from deepface import DeepFace


def embedding(image):
    faces = DeepFace.represent(image, model_name="SFace", detector_backend="opencv")
    if len(faces) != 1:
        raise ValueError("Exactly one face must be visible.")
    return faces[0]["embedding"]


def exposure_level(frame):
    height, width = frame.shape[:2]
    center = frame[height // 4:height - height // 4, width // 4:width - width // 4]
    return np.percentile(cv2.cvtColor(center, cv2.COLOR_BGR2GRAY), 90)


def capture(index):
    camera = cv2.VideoCapture(index, cv2.CAP_DSHOW)
    try:
        for i in range(20):  # Give auto-exposure more frames when the scene starts dark.
            ok, frame = camera.read()
            if not ok:
                raise RuntimeError("Could not read webcam. Check camera access or --camera.")
            if i >= 4 and exposure_level(frame) >= 80:
                return frame
        level = exposure_level(frame)
        if level < 20:
            raise ValueError("Too dark. Light your face from the front and try again.")
        print("Dim image. Center your face and add front lighting if verification fails.", flush=True)
        # Lift shadows while preserving highlights and limiting noise amplification.
        curve = np.rint(255 * (np.arange(256) / 255) ** 0.70).astype(np.uint8)
        frame = cv2.LUT(frame, curve)
        return frame
    finally:
        camera.release()


def attempt(reference, args):
    try:
        probe = str(args.image.resolve(strict=True)) if args.image else capture(args.camera)
        result = DeepFace.verify(reference, embedding(probe), model_name="SFace", silent=True)
        matched = bool(result["verified"])
        print(f"{'MATCH' if matched else 'DENY'}  distance={result['distance']:.3f}  "
              f"threshold={result['threshold']:.3f}", flush=True)
        return matched
    except Exception as error:
        print(f"DENY  {error}", file=sys.stderr, flush=True)
        return False


def respond(port, reference, args):
    if port.read(1) == b"R":
        port.write(b"Y" if attempt(reference, args) else b"N")
        port.flush()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="Clear photo of the authorized person")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--image", type=Path, help="Compare a second photo offline")
    mode.add_argument("--port", help="Listen for verification requests, e.g. COM5")
    parser.add_argument("--camera", type=int, default=0, help="Webcam index (default 0)")
    args = parser.parse_args()
    reference = embedding(str(args.reference.resolve(strict=True)))
    if args.port:
        with serial.Serial(args.port, 115200, timeout=1, write_timeout=1) as port:
            print("Ready. Waiting for FPGA request. Press Ctrl+C to stop.", flush=True)
            while True:
                respond(port, reference, args)
    if not args.image:
        input("Look at the webcam and press Enter to verify. ")
    return 0 if attempt(reference, args) else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as error:
        sys.exit(f"Could not start verification: {error}")
