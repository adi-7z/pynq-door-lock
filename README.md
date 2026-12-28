# PYNQ-Z2 Door Lock

ADDC lab project. The Verilog FSM checks a four-digit PIN using digits 0–3 and drives the board LEDs. The laptop app checks a PIN and a saved voice phrase. For the board demo, VIO supplies the voice result.

## Laptop demo

On 64-bit Windows 10/11, unzip the repo and double-click **Setup Door Lock.bat**. The first run downloads Python and the voice models. Use **Launch Door Lock.bat** after that. For a share link, choose ngrok during setup and enter your authtoken.

Create a profile in the app to try voice sign-in. The password for **Edit** is `1234`.

## FPGA demo

From the repo folder in Vivado's Tcl Console, run `source fpga/build.tcl`. From another folder, use the full path in braces. The project is saved as `fpga/build/door_lock.xpr`.

- **Laptop only:** Run Behavioral Simulation with `tb_pin_lock` as the top. Enter `run all` and look for `PASS`.
- **On the board:** Connect PROG-UART. In Hardware Manager, use **Open Target > Auto Connect > Program Device**. Load `pynq_z2_top.bit` and `debug_nets.ltx` from `fpga/build/door_lock.runs/impl_1/`. Add the probes to the VIO dashboard.

Source `fpga/vio_demo.tcl` after programming. The four onboard buttons enter digits directly: BTN0=0, BTN1=1, BTN2=2, and BTN3=3. Press the buttons for `0123` to try a wrong PIN, or `0122` for the correct PIN. The FPGA debounces each button and treats each press as one digit. Press all four buttons together to reset the lock.

VIO supplies only the voice result. In the dashboard, `probe_out0` is `voice_verified` and `probe_out1` is `voice_valid`; `probe_in0` is `pin_verified`, `probe_in1` is `voice_ready`, `probe_in2` is `unlock`, and `probe_in3` shows the LEDs. A wrong PIN makes all four LEDs flash three times. A correct PIN lights them for one second; when `probe_in1` (`voice_ready`) goes high, run `lock_voice 1` for voice pass or `lock_voice 0` for voice fail. The helper first clears `voice_valid`, then sends the result and a valid pulse. Check that `probe_in2` (`unlock`) goes high after a pass. To repeat, press all four buttons together.

[Verilog FSM](fpga/pin_lock.v) | [Web app](voice/web_app.py) | [ARM integration notes](fpga/arm-feasibility.md)

## ARM + FPGA prototype

See [ARM setup and tests](arm/README.md) for the separate AXI build, JTAG/NFS boot and phone enrollment. Hardware validation is pending.
