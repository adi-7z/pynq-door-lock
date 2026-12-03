# Door Lock

A Windows smart-lock prototype that verifies a saved profile using a PIN and the user's voice. Four on-screen buttons simulate the PYNQ-Z2 controls. FPGA integration is planned.

## Use

Choose **New profile**, set a PIN of 1–8 presses, and record five seconds of speech. To unlock, select your profile, enter your PIN, and speak again. Profiles and recordings stay on the computer.

## Setup

Requires Windows x64, Python 3.11, the .NET 8 SDK, and the Windows App SDK 1.8 runtime. Save the [speaker model](https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx) in `voice/models/`. From the repository root, run:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python -m pip install -r voice/requirements.txt
dotnet run --project voice/WinUI/VoiceGate.csproj -c Release
```

## Source

| Location | Purpose |
| --- | --- |
| `voice/WinUI/` | Windows interface and PIN keypad |
| `voice/engine.py` | Microphone input and voice matching |
| `voice/profiles.py` | Profile storage and sign-in |
