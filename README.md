# PYNQ-Z2 Door Lock

The web demo checks a virtual PIN and verifies the speaker and enrolled phrase. The Vivado demo checks the PIN in FPGA logic and uses VIO to supply the voice result.

- [voice/web_app.py](voice/web_app.py) runs the Streamlit interface. The voice engine and profile code live beside it.
- [fpga/pin_lock.v](fpga/pin_lock.v) is the standalone PIN state machine. The wrapper, constraints, testbench and Vivado scripts are in [fpga/](fpga/).

## Software setup and ngrok

On a 64-bit Windows 10/11 laptop, extract the project ZIP and double-click **Setup Door Lock.bat** with internet access. It installs Python and the voice models, then opens the app. Choose ngrok during setup and enter your own authtoken if you want a public link. On later runs use **Launch Door Lock.bat**. Keep its window open during the demo.

Choose **New profile** to enroll. Use **Edit** with the default admin password **1234** to manage profiles.

## Program and demo in Vivado

1. In Vivado’s Tcl Console, run `source {C:/path/to/PBL/fpga/build.tcl}` with your project path. It selects the PYNQ-Z2 device (`xc7z020clg400-1`) and builds the bitstream. Reopen the generated project through **File → Open Project** and select `fpga/build/door_lock.xpr`. For simulation, choose **Run Behavioral Simulation** with `tb_pin_lock` as the simulation top. Enter `run all` in the Tcl Console and look for `PASS`.
2. Connect the powered board’s **PROG-UART** port with a USB data cable. Go to **Hardware Manager → Open Target → Auto Connect → Program Device**. Load `pynq_z2_top.bit` and `debug_nets.ltx` from `fpga/build/door_lock.runs/impl_1/`. In the VIO dashboard, add all probes.
3. Run `source {C:/path/to/PBL/fpga/vio_demo.tcl}` in the Tcl Console. Run the following commands in order:

```tcl
lock_drive auth_reset 1
lock_drive auth_reset 0
lock_drive voice_valid 0
lock_pin 0123
```

After the three LED flashes finish, run `lock_pin 0122`. After the one-second PIN success light, wait for `voice_ready = 1`. Run `lock_drive voice_verified 1`, then `lock_drive voice_valid 1`. Confirm `unlock = 1`. For a rejection demo, pulse reset again, run `lock_drive voice_valid 0`, and submit `lock_pin 0122`. Once ready, run `lock_drive voice_verified 0`, then `lock_drive voice_valid 1`. Confirm `unlock = 0`.

To enter digits in the GUI, set `digit` and toggle `enter` 0 → 1 → 0 for each digit. Use `lock_pin` to stay within the 1.5-second gap. The core uses the board’s 125 MHz clock and four onboard LEDs. [PYNQ-Z2 pin constraints](https://github.com/Xilinx/xup_fpga_vivado_flow/blob/main/source/pynq-z2/lab5/uart_led_pins_pynq.xdc)

## Future connection

After a physical PIN passes, call `Profiles.verify_voice(name, audio)` with mono 16 kHz float32 audio. Use `result.passed` for the voice decision and `result.speaker_similarity` for the raw score. For the board-side handshake and model feasibility, see [Arm feasibility](fpga/arm-feasibility.md).
