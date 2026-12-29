# PYNQ-Z2 Smart Door Lock

Two-factor smart door lock combining a **125 MHz Verilog PIN sequence detector** in PYNQ-Z2 Programmable Logic (PL) with an **offline laptop AI voice pipeline** (**GTCRN** neural denoiser + **Silero VAD** + **CAM++ & NeMo TitaNet-Large** speaker ensemble + **Whisper `small.en` INT8** phrase verification) in Streamlit, linked live over USB-UART through a **bare-metal ARM Cortex-A9 UART-to-AXI bridge**.

---

## 1. Setup (One-Time on Windows 10/11)

Double-click **Setup Door Lock.bat**. It installs a local Python 3.11 runtime, downloads the offline voice models (GTCRN, Silero VAD, CAM++, NeMo TitaNet-Large, Whisper `small.en` INT8), and optionally configures **ngrok** so you can open the app on your phone over HTTPS.

- Default Administrator password in **Edit**: `1234`

---

## 2. Full Hardware + Phone/Laptop Demo (UART ↔ Cortex-A9 ↔ AXI ↔ PL)

1. Connect the PYNQ-Z2 via the **PROG-UART** Micro-USB cable (jumper in **JTAG** mode) and power it on.
2. In PowerShell from the repo root, program `door.bit` and start the bare-metal Cortex-A9 bridge:
   ```powershell
   .\arm\board.ps1 Bridge
   ```
   XSDB loads the FPGA bitstream, initializes PS7 (`UART0` at `115200 8N1` and `M_AXI_GP0` at `0x41200000`), starts `uart_bridge.elf` on Cortex-A9 Core 0, and disconnects cleanly.
3. Double-click **Launch Door Lock.bat** (opens `http://127.0.0.1:8517` locally; for phone access, run `ngrok http 8517` manually in a separate terminal).
4. In the app, expand **PYNQ-Z2 Bridge** and click **Connect PYNQ-Z2** (auto-detects the board's COM port).
5. **Two-Factor Unlock & Live PIN Updates:**
   - Select a profile — its 4–8 digit PIN (digits `0`–`3`) is written immediately over UART → Cortex-A9 → AXI GPIO (`0x41200000`).
   - Enter the PIN on physical buttons **`BTN0`–`BTN3`** (`BTN0=0`, `BTN1=1`, `BTN2=2`, `BTN3=3`). Wait 1.5 s after the last digit:
     - **Wrong PIN:** All four LEDs flash 3×.
     - **Correct PIN:** All four LEDs light for 1 s and `voice_ready` goes high on the website.
   - Record your saved phrase on your phone/laptop and tap **Unlock**. The app displays the fused speaker match score, heard transcript, speech duration, and SNR, and sends the verdict and 9-bit attempt tag over UART → AXI to transition the PL FSM to `UNLOCKED`.
   - Use **Change PIN** (while unlocked or under **Edit**) to update a user's 4–8 digit PIN live without reprogramming the FPGA, or **Add extra voice sample** while unlocked to calibrate an additional microphone (e.g., phone + laptop).
   - Tap **Lock** in the app—or press **all four board buttons together**—to relock.

*(Without the board plugged in, leave **PYNQ-Z2 Bridge** disconnected to test enrollment, PIN changes, and voice verification using the on-screen keypad.)*

---

## 3. Standalone VIO FPGA Check (Verify PL Independently)

The original Vivado Virtual Input/Output (VIO) flow is kept intact to test the PL FSM without UART or Python:

1. In Vivado's Tcl Console from the repo root, run `source fpga/build.tcl` (creates `fpga/build/door_lock.xpr` and builds `pynq_z2_top.bit` + `debug_nets.ltx`).
2. Program the board in Vivado Hardware Manager and run `source fpga/vio_demo.tcl`.
3. Press `0123` (wrong PIN → LEDs flash 3×) or `0122` (correct PIN → LEDs light 1 s, `probe_in1` / `voice_ready` goes high).
4. Run `lock_voice 1` (accept) or `lock_voice 0` (reject) in Tcl and watch `probe_in2` (`unlock`). Press all four buttons together to reset.

---

## Project Layout

- [fpga/pin_lock.v](fpga/pin_lock.v) & [fpga/buttons.v](fpga/buttons.v) — 6-state PIN sequence detector FSM and 10 ms button synchronizer/debouncer
- [fpga/arm_lock.v](fpga/arm_lock.v) & [fpga/door_top.v](fpga/door_top.v) — AXI GPIO session wrapper (4–8 digit dynamic PINs, 9-bit attempt tag, 30 s timeout)
- [fpga/pynq_z2_top.v](fpga/pynq_z2_top.v) & [fpga/vio_demo.tcl](fpga/vio_demo.tcl) — Standalone VIO hardware verification wrapper
- [arm/uart_bridge.S](arm/uart_bridge.S), [arm/board.ps1](arm/board.ps1), [arm/jtag.tcl](arm/jtag.tcl) — Bare-metal Cortex-A9 UART0 ↔ AXI GPIO bridge and JTAG loader ([details](arm/README.md))
- [voice/web_app.py](voice/web_app.py), [voice/uart_bridge.py](voice/uart_bridge.py), [voice/profiles.py](voice/profiles.py), [voice/engine.py](voice/engine.py) — Streamlit UI, serial client, encrypted PIN/profile store, and offline AI voice engine
