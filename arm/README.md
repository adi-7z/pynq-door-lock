# Bare-Metal Cortex-A9 UART-to-AXI Bridge

Connects the laptop/phone Streamlit app (`voice/web_app.py`) directly to the PYNQ-Z2 Programmable Logic (`fpga/arm_lock.v`) over the board's existing **PROG-UART** USB cable—no Linux image, SD card, Ethernet IP setup, or manual VIO commands required.

## Architecture & Register Map

1. **USB-UART (`115200 8N1`):** Host `pyserial` (`voice/uart_bridge.py`) exchanges newline-delimited ASCII frames with Zynq PS `UART0` (`0xE0000000`, MIO 14/15):
   - `P\n` → `PONG\n` (port handshake / auto-detection)
   - `?\n` → `S<8-hex>\n` (reads 32-bit PL status register)
   - `W<8-hex>\n` → writes 32-bit PL control register, settles, and returns `S<8-hex>\n`
2. **Dual-Channel AXI GPIO (`0x41200000` at 125 MHz `FCLK0`):**
   - **Channel 1 (`0x41200000`, PS → PL `control`):**
     - `[15:0]` right-aligned base-4 PIN digits (`0`–`3`, 2 bits/digit)
     - `[19:16]` PIN length (`4` to `8`)
     - `[20]` session enable (`1` = armed, `0` = reset/locked)
     - `[21]` `voice_verified` (`1` = pass, `0` = fail)
     - `[22]` `voice_valid` strobe
     - `[31:23]` 9-bit `attempt` tag (must match PL attempt counter)
   - **Channel 2 (`0x41200008`, PL → PS `status`):**
     - `[0]` `pin_verified`
     - `[1]` `voice_ready` (30 s hardware window active)
     - `[2]` `unlock`
     - `[11:3]` 9-bit `attempt` counter

## Board Commands (Windows PowerShell)

Default tool path is `C:\AMDDesignTools\2026.1\Vivado\bin` (override with `-Bin`). Set the PYNQ-Z2 boot jumper to **JTAG**.

```powershell
.\arm\board.ps1 Probe     # List connected JTAG targets without programming
.\arm\board.ps1 Compile   # Assemble & link uart_bridge.elf and axis.elf (no board needed)
.\arm\board.ps1 Bridge    # Program door.bit and start Cortex-A9 UART-to-AXI bridge for Streamlit
.\arm\board.ps1 Test      # Standalone XSDB AXI GPIO button/LED check (press 0122 twice)
.\arm\board.ps1 Cpu       # Standalone Cortex-A9 axis.elf self-test (press 0122 twice)
.\arm\board.ps1 Build     # Rebuild door.bit, door.hwh, ps7_init.tcl, door.xsa, timing.rpt in Vivado
```

## Offline Verification (No FPGA Required)

Run the Verilog testbenches and Python UART-to-RTL co-simulation tests from the repository root:

```powershell
iverilog -g2012 -s tb_pin_lock -o fpga/build/tb_pin_lock.vvp fpga/pin_lock.v fpga/tb_pin_lock.v
vvp fpga/build/tb_pin_lock.vvp

iverilog -g2012 -s tb_arm -o fpga/build/tb_arm.vvp fpga/pin_lock.v fpga/buttons.v fpga/arm_lock.v fpga/tb_arm.v
vvp fpga/build/tb_arm.vvp

python -m unittest discover -s voice -v
python arm/test_link.py
```
