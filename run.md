# Quick Run & Demo Guide

## 1. One-Time Setup
Double-click **Setup Door Lock.bat** (installs Python env, offline voice models — GTCRN, Silero VAD, CAM++, TitaNet-Large, Whisper `small.en` — and optional ngrok).  
Default **Edit** admin password: `1234`.

## 2. Start Board Bridge (PYNQ-Z2)
1. Set boot jumper to **JTAG**, connect **PROG-UART**, and power on the board.
2. In PowerShell from the repo root:
   ```powershell
   .\arm\board.ps1 Bridge
   ```

## 3. Launch App (Laptop + Phone)
Double-click **Launch Door Lock.bat**.  
Open `http://127.0.0.1:8517` locally. For phone access, run `ngrok http 8517` manually in a separate terminal.

## 4. Live Demo Flow
1. Expand **PYNQ-Z2 Bridge** → click **Connect PYNQ-Z2** (auto-detects COM port).
2. Select a profile (its 4–8 digit PIN is loaded onto the FPGA automatically).
3. Enter the PIN on **`BTN0`–`BTN3`** (`BTN0=0`, `BTN1=1`, `BTN2=2`, `BTN3=3`) and wait **1.5 s**:
   - **Wrong PIN:** All 4 LEDs flash 3×.
   - **Correct PIN:** All 4 LEDs light 1 s and `voice_ready=1` appears in the app.
4. Record your saved phrase (30 s window) and tap **Unlock** → app shows `unlock=1` confirmed by the PL.
5. **Live PIN change (optional):** Open **Change PIN** (while unlocked or in **Edit**), save a new 4–8 digit PIN, tap **Lock** (or press **all 4 board buttons together**), then test the old (rejected) and new (accepted) PIN on the board.

## Quick Alternatives
- **No board plugged in:** Leave **PYNQ-Z2 Bridge** disconnected to use the on-screen keypad.
- **Standalone VIO PL check:** In Vivado Tcl Console run `source fpga/build.tcl`, program `pynq_z2_top.bit` + `debug_nets.ltx`, run `source fpga/vio_demo.tcl`, press `0122`, then run `lock_voice 1` or `lock_voice 0`.
