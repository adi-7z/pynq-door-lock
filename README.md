# PYNQ-Z2 Door Lock

ADDC lab project. The Verilog FSM checks a four-digit PIN using digits 0–3 and drives the board LEDs. The laptop app checks a PIN and a saved voice phrase. In board mode, Vivado VIO passes the voice result to the FPGA over USB.

## Laptop demo

On 64-bit Windows 10/11, unzip the repo and double-click **Setup Door Lock.bat**. The first run downloads Python and the voice models. Use **Launch Door Lock.bat** after that. For a share link, choose ngrok during setup and enter your authtoken.

Create a profile in the app to try voice sign-in. The password for **Edit** is `1234`.

## FPGA demo

From the repo folder in Vivado's Tcl Console, run `source fpga/build.tcl`. From another folder, use the full path in braces. The project is saved as `fpga/build/door_lock.xpr`.

- **Laptop only:** Run Behavioral Simulation with `tb_pin_lock` as the top. Enter `run all` and look for `PASS`.
- **On the board:** Connect PROG-UART. In Hardware Manager, use **Open Target > Auto Connect > Program Device**. Load `pynq_z2_top.bit` and `debug_nets.ltx` from `fpga/build/door_lock.runs/impl_1/`. Add the probes to the VIO dashboard.

## PIN + voice

1. Enroll in the laptop app first. The FPGA uses one shared PIN, `0122`. Each profile keeps its own voice and phrase.
2. After programming, run these commands in Vivado on the same Windows laptop. Adjust the path to your checkout.

```tcl
source {C:/path/to/ADDC/fpga/vio_demo.tcl}
lock_start
```

3. Open **Launch FPGA Lock.bat** and visit [localhost:8518](http://127.0.0.1:8518). Keep Vivado open.
4. With the current XDC, press **BTN3, BTN2, BTN1, BTN1** for `0122`. Release between presses and keep gaps under 1.5 seconds. A correct PIN lights all four LEDs for one second. A wrong PIN gives three flashes.
5. Select a profile, record the phrase and click **Unlock**. The app shows the FPGA's unlock status. Hold all four buttons to reset. Run `lock_stop` in Vivado to stop the bridge.

For a manual demo, stop the bridge and run `lock_voice 1` or `lock_voice 0` when `voice_ready` is high.

[Verilog FSM](fpga/pin_lock.v) | [Web app](voice/web_app.py) | [ARM integration notes](fpga/arm-feasibility.md)

## ARM + FPGA prototype

See [ARM setup and tests](arm/README.md) for the separate AXI build, JTAG/NFS boot and phone enrollment. Hardware validation is pending.
