# Door Lock

Door Lock is a Windows desktop prototype for a PYNQ-Z2 smart lock. A user selects a local profile, enters a sequence on four buttons, and speaks into the laptop microphone. A matching PIN and voice unlock the app. The board and physical lock are future integration work.

## Start here

On the configured laptop, open **Voice Gate.lnk** in the project root. Choose **New profile**, enter a name and a PIN of 1–8 presses using digits 0–3, then select **Record & save** and speak for five seconds. To sign in later, select that profile and repeat the PIN and voice check. The model verifies the speaker, so the sentence can change.

## Code map

| File | Responsibility |
| --- | --- |
| `voice/WinUI/GateWindow.cs` | Active WinUI 3 screens, PIN keypad, profile avatars, microphone meter, administrator prompt, and worker process. Start with `Home`, `Form`, `EditProfiles`, or `Request` depending on the change. |
| `voice/WinUI/App.xaml` and `App.xaml.cs` | WinUI resources and application startup. |
| `voice/WinUI/VoiceGate.csproj`, `app.manifest`, `Door.ico` | x64 .NET 8 build, Windows App SDK dependencies, per-monitor DPI settings, and application icon. The project excludes synchronization-conflict copies from compilation. |
| `voice/profiles.py` | Worker entry point, named-profile storage, migration, ordering, enrollment, and sign-in. |
| `voice/engine.py` | Microphone capture, speech detection, embedding extraction, similarity threshold, PIN hashing, and original single-user storage. |
| `voice/models/` and `voice/requirements.txt` | Local speaker model and pinned Python dependencies for the active app. |
| `voice/app.pyw` | Earlier single-profile Tk interface. Make desktop UI changes in WinUI. |
| `face_gate.py` and root `requirements.txt` | Separate DeepFace prototype with an optional serial interface. The voice app runs independently. |

## Build and run

Run PowerShell from the project root. This checkout uses x64 Python 3.11 and an existing `.venv`. On a fresh machine, create that environment with `py -3.11 -m venv .venv`, then install the voice dependencies:

```powershell
.\.venv\Scripts\python.exe -m pip install -r .\voice\requirements.txt
```

If the environment was created with uv and has no pip, use `uv pip install --python .venv\Scripts\python.exe -r voice\requirements.txt`. The expected model is `voice/models/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx`. If missing, download the identically named file from the [sherpa-onnx speaker model release](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models).

Model SHA-256: 98DAF9BCF1C8ABF3DB374FEC4C27A5EDA7C58705BB3F180D057B085A72A88BB5

Use a .NET 8 SDK and the Windows App SDK 1.8 x64 runtime. Close Door Lock before rebuilding so Windows releases the executable.

```powershell
$dotnet = "$env:LOCALAPPDATA\PBLTools\dotnet\dotnet.exe"
if (!(Test-Path $dotnet)) { $dotnet = "dotnet" }
& $dotnet build .\voice\WinUI\VoiceGate.csproj -c Release
if ($LASTEXITCODE -eq 0) {
    & .\voice\WinUI\bin\Release\net8.0-windows10.0.19041.0\win-x64\VoiceGate.exe
}
```

Keep the build output under the project tree. The executable searches its ancestors for `profiles.py` and resolves the interpreter from the project’s `.venv`. Copying the EXE alone will break worker discovery.

## How the UI and backend communicate

Each call to `GateWindow.Request` starts one local Python process. WinUI writes one UTF-8 JSON request to stdin, reads newline-delimited JSON from stdout, and waits for the worker to exit. Keep diagnostics on stderr. The worker reports application errors with an `error` field, so the process exit code alone cannot indicate success.

| Action | Request fields besides `action` | Result |
| --- | --- | --- |
| `list` | None | Ordered `names` and input `devices`. |
| `create` | `name`, `pin`, `device` | Meter events with `level`, then `ok` or `error`. |
| `login` | Same as create | Checks the selected profile’s PIN before recording. Returns success only after the speaker check passes. |
| `manage` | `original`, `ordered` | Commits the new order and deletes omitted names together. Rejects a stale original list. |

Audio capture runs for five seconds at 16 kHz. The backend selects the stronger captured channel, adjusts quiet recordings, checks for speech with WebRTC VAD, then computes a normalized CAM++ embedding using sherpa-onnx. Login compares it with the selected profile using a dot product and a threshold of 0.50. This prototype has no replay detection.

## Persistence and permissions

SQLite data lives at `%LOCALAPPDATA%\PBLVoiceGate\voice.db`. The `profiles` table holds the name, PIN salt and hash, embedding, and original enrollment WAV. Login recordings are transient. PINs use PBKDF2-HMAC-SHA256 with 200,000 iterations. The `ordering` table stores display positions. Existing single-user data from `profile` is imported as **Original profile** and may have no WAV.

**Edit** requests Windows elevation before showing the management screen. The Python worker and database still run under the current account. The prompt is a UI gate; another process with write access to the database can modify it. For storage tests, instantiate `Profiles` with a temporary directory so real enrollments stay intact.

## Checks for future changes

- Reopen the app after enrolling a test profile. Verify a matching PIN and voice succeed, a wrong PIN stops before capture, and another speaker or silence fails.
- Check one-press and eight-press PINs, repeated digits, backspace, and an existing four-press profile. Keep UI validation and `Gate.pin_hash` in sync.
- Cancel the administrator prompt, cancel an unsaved edit, then test saving a reorder and removal with disposable profiles. Reopen to verify persistence.
- Keep the desktop UI compact: four numeric keys, dots only for entered digits, a dark title bar, and short control labels. Check enrollment and sign-in at Windows display scaling above 100%.

## FPGA handoff

The four on-screen keys represent BTN0–BTN3. The voice app currently has no FPGA transport. The older face demo illustrates a 115200-baud request/reply exchange using ASCII R for a request and Y/N for its result. Before reusing that protocol, define where the PIN and selected profile are checked, bind each reply to one active attempt, and specify timeout and relock behavior. Hardware validation remains open.
