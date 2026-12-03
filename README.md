<img width="492" height="667" alt="image" src="https://github.com/user-attachments/assets/6bb296ae-d559-4576-9e6e-91358b4ba5a7" />


# Door Lock

A Windows smart-lock prototype that verifies a saved profile using a PIN and the user's voice. Four on-screen buttons simulate the PYNQ-Z2 controls. FPGA integration is planned.

## Use

Choose **New profile**, set a PIN of 1–8 presses, and set a security question and record its English answer. To unlock, select your profile, enter your PIN, and say the saved answer. Profiles and recordings stay on the computer.

## Setup

Requires Windows x64, Python 3.11, the .NET 8 SDK, and the Windows App SDK 1.8 runtime. Save the [speaker model](https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx) in `voice/models/`. Extract the [English speech model](https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip) under `voice/models/`. Use **Profiles → Edit → Edit spoken answer** to change a question or configure an older profile. From the repository root, run:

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
