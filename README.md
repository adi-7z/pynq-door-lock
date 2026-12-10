# PYNQ-Z2 Door Lock

ADDC lab project. The Verilog FSM checks a four-digit PIN using digits 0–3 and drives the board LEDs. The laptop app checks a PIN and a saved voice phrase. For the board demo, VIO supplies the voice result.

## Laptop demo

On 64-bit Windows 10/11, unzip the repo and double-click **Setup Door Lock.bat**. The first run downloads Python and the voice models. Use **Launch Door Lock.bat** after that. For a share link, choose ngrok during setup and enter your authtoken.

Create a profile in the app to try voice sign-in. The password for **Edit** is `1234`.

## FPGA demo

From the repo folder in Vivado's Tcl Console, run `source fpga/build.tcl`. From another folder, use the full path in braces. The project is saved as `fpga/build/door_lock.xpr`.

- **Laptop only:** Run Behavioral Simulation with `tb_pin_lock` as the top. Enter `run all` and look for `PASS`.
- **On the board:** Connect PROG-UART. In Hardware Manager, use **Open Target > Auto Connect > Program Device**. Load `pynq_z2_top.bit` and `debug_nets.ltx` from `fpga/build/door_lock.runs/impl_1/`. Add the probes to the VIO dashboard.

Source `fpga/vio_demo.tcl` after programming. Reset and try a wrong PIN:

```tcl
lock_drive auth_reset 1
lock_drive auth_reset 0
lock_drive voice_valid 0
lock_pin 0123
```

After all four LEDs flash three times, enter `lock_pin 0122`. The LEDs light for one second. When `voice_ready` is 1, run `lock_drive voice_verified 1` followed by `lock_drive voice_valid 1`. Check that `unlock` goes high. To repeat the demo, pulse reset and set `voice_valid` back to 0 before entering the PIN.

[Verilog FSM](fpga/pin_lock.v) | [Web app](voice/web_app.py) | [ARM integration notes](fpga/arm-feasibility.md)
