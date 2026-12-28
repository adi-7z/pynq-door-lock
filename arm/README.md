# PYNQ-Z2 lab build

The original VIO and Streamlit demos remain separate. This path uses one active
profile per board. It needs a working Linux system on the Cortex-A9. A pendrive
is optional during development. Board operation, boot and CAM++ resource
usage need checking on your setup.

## Run from the repository root without hardware

Install NumPy and cryptography in a test environment. Run these commands separately.

```sh
iverilog -g2012 -s tb_pin_lock -o old.vvp fpga/pin_lock.v fpga/tb_pin_lock.v
vvp old.vvp
iverilog -g2012 -s tb_arm -o session.vvp fpga/pin_lock.v fpga/buttons.v fpga/arm_lock.v fpga/tb_arm.v
vvp session.vvp
python -m unittest discover -s voice -v
python arm/smoke.py
node --check voice/static/app.js
```

Tests use simulated registers and embeddings. The smoke test creates temporary
credentials and starts a loopback server. It never operates the board.

## Windows hardware check without Linux or USB storage

Run these separately in a PowerShell terminal at the repository root. The
default tool directory is C:\AMDDesignTools\2026.1\Vivado\bin. Use -Bin for
another installation. Probe lists the targets without programming anything.

```powershell
.\arm\board.ps1 Probe
.\arm\board.ps1 Build
.\arm\board.ps1 Test
```

Skip Build when a complete, matching set of door.bit, door.hwh, ps7_init.tcl
and timing.rpt is already in fpga/build/arm. Build uses a temporary project and
copies the results back. The XSA is needed later for the Linux build.

Test is for an isolated lab board with LEDs only. Disconnect any real actuator.
Use JTAG boot mode. Test resets the Zynq, replaces the current volatile design,
and leaves Linux stopped. It expects a single XC7Z020. Press 0, 1, 2, 2 on
the board twice, once for each prompt. The first result simulates voice
rejection and the second simulates acceptance. The script checks the unlock
bit over AXI and clears the configuration. It does not write flash. The
physical board check is separate from speaker recognition and DDR stress tests.

For a software check, run `python arm/test_link.py` with Icarus Verilog on PATH.
It sends the production Python GPIO words to the RTL and drives bouncing
button signals at a reduced simulation clock. Test coverage includes leading
zeros, lengths 4 to 8, excess digits, rejected and accepted voice results,
the reset chord, expiry and a stale result after a new PIN.

## Run code on Cortex-A9 core 0 before installing Linux

With only LEDs connected, use JTAG boot mode and run `.\arm\board.ps1 Cpu`
from PowerShell. This uses the compiler and linker bundled with this PC's
AMD 2026.1 installation, the existing door.bit and its ps7_init.tcl.
It resets the board and runs axis.elf from DDR at 0x02000000.
The program polls the GPIO and supplies simulated reject and accept results.
XSDB polls the CPU's DDR progress word at 0x03000000. Enter 0122 once per
prompt within 45 seconds. Success exercises a small area of DDR, not a full
memory stress test. On timeout power cycle before retesting if reset fails.
This test is separate from the older Test command, where XSDB drives GPIO.

## Experimental RAM-only Linux and Python check

This optional Buildroot path is for serial console and UIO only. No website,
network, voice dependencies, persistent changes or external storage are needed
on the board. It has not been booted on hardware yet. Use a non-root x86-64
Ubuntu account (native or WSL2). On Windows, installation from administrator
PowerShell uses `wsl --install -d Ubuntu`. Reboot if prompted, complete Ubuntu
account setup, then open Ubuntu in the repo using `wsl -d Ubuntu` from the
project directory. The script builds inside the Linux home directory and
copies only zImage and door.dtb back into fpga/build/arm. Downloads require
internet. Use the same checkout as the verified bitstream.

```sh
sudo apt update
sudo apt install build-essential bash bc binutils bison bzip2 cpio curl device-tree-compiler file flex gawk git gzip libncurses-dev libssl-dev make patch perl python3 rsync tar unzip wget xz-utils
bash arm/ramboot/build.sh
```

Open the UART console on the board's COM port (previously COM5) at 115200
8N1, flow control off. From Windows PowerShell run `.\arm\board.ps1 Linux`.
The command resets the board and loads the bitstream, initializes PS and DDR,
then starts the ARM Linux zImage with embedded initramfs at 0x04000000 and
the device tree at 0x0c000000. Use a private bench because the default
Buildroot root login has no password. At the Linux serial console run

```sh
uname -m
free -m
python3 --version
cat /sys/class/uio/uio*/maps/map0/addr
python3 /opt/lock/verify.py
```

Press 0122 twice when prompted. This verifies Python on the board and uses
simulated voice decisions. Benchmark CAM++ separately once Linux works.
Power loss clears this RAM filesystem.

## Build the hardware

In a fresh Vivado 2026.1 session with the TUL PYNQ-Z2 board preset installed,
run `source fpga/build_arm.tcl` from the repo root. Use a short path without
spaces for the project if needed, e.g. set `env(LOCK_BUILD)` in Tcl to a
dedicated build directory. The script recreates the door_arm project there.
The hardware description door.xsa and bitstream door.bit are separate files in fpga/build/arm. Check
timing.rpt, DDR, UART, Ethernet, GPIO address and actual FCLK0 (125 MHz).
The original fpga/build.tcl rebuilds the VIO version.

Channel 1 at offset 0 is an output from Linux. Bits 15:0 hold the right-aligned
base-4 PIN, 19:16 the length, 20 enable, 21 pass, 22 valid and 31:23 the
attempt number. Channel 2 at offset 8 returns pin_verified, voice_ready and
unlock in bits 0, 1 and 2, followed by the nine-bit attempt number in 11:3.
Keep control at zero until selection. The shared clock avoids a clock crossing.
The attempt counter wraps after 512 attempts. The software checks the session
token and the hardware checks the tag. Neither provides audio replay protection.

## Boot without a pendrive

On a Linux host with matching PetaLinux tools, source settings.sh and create
a Zynq project. Import the directory containing only the exported door.xsa
with `petalinux-config --get-hw-description=/absolute/path/to/export`.

1. In Image Packaging Configuration choose NFS root, configure the server IP
   and exported root directory. Enable kernel-level IP autoconfiguration,
   NFS client, root over NFS, Ethernet MAC and board PHY support built in.
   Use a private lab network with a DHCP reservation for the board. Restrict
   the export to that board. The host must stay connected.
2. Enable CONFIG_UIO and CONFIG_UIO_PDRV_GENIRQ. In the generated device tree
   locate the AXI GPIO node for lock_gpio. Override its compatible property in
   project-spec/meta-user/recipes-bsp/device-tree/files/system-user.dtsi, e.g.
   `&lock_gpio { compatible = "generic-uio"; status = "okay"; };` with the
   actual generated label. Append `uio_pdrv_genirq.of_id=generic-uio` to
   the kernel command line. Keep the NFS and console arguments.
3. Include Python 3.10+ with SSL, sqlite3, pip and venv, NumPy, cryptography
   and CA certificates in the ARMv7 rootfs. Build with `petalinux-build`.
   Extract images/linux/rootfs.tar.gz as root into a fresh NFS export
   preserving ownership and permissions. Check the NFS service and bootargs.
4. Copy the matching door.bit to images/linux/system.bit after building. Connect JTAG, UART and Ethernet. Select JTAG boot and power cycle.
   From the built PetaLinux project run `sh /path/to/repo/arm/boot.sh`.
   Watch the serial console. Check `uname -m`, `ldd --version`, `free -m`
   and `python3 --version`. Match /sys/class/uio/uio*/maps/map0/addr against
   Vivado Address Editor. Grant the service account access only to this UIO
   device. Wrong mappings can operate unrelated hardware.
5. For later USB deployment rebuild with EXT4 root, USB host, mass storage,
   SCSI disk and EXT4 built in. Set the USB root partition and rootwait,
   extract the rootfs to it, then repeat JTAG boot.

See AMD UG1144 [NFS setup](https://docs.amd.com/r/2026.1-English/ug1144-petalinux-tools-reference-guide/PetaLinux-Configuration-and-Build-System-Image)
and [JTAG](https://docs.amd.com/r/2026.1-English/ug1144-petalinux-tools-reference-guide/Additional-Options-for-Booting-with-JTAG).

## Run on ARM

Copy arm/ and voice/ into the Linux filesystem. The weights are ignored by Git.
Run `python arm/model.py` on a networked machine before copying. This downloads
only CAM++ and checks the SHA256 from setup-door-lock.ps1. Copy voice/models/
as well. Do not copy Windows packages.
Use an ARMv7 glibc 2.35+ environment for the pinned sherpa wheel. Check for
compatible wheels or cross-build missing dependencies before the lab.

```sh
python3 -m venv --system-site-packages .venv
. .venv/bin/activate
python -m pip install -r arm/requirements.txt
python arm/benchmark.py reference.wav different_take.wav
python arm/benchmark.py reference.wav other_speaker.wav
```

Use independent mono 16 kHz PCM16 WAVs. Check peak RSS, recognition scores and
elapsed time before enabling phrase checks. The initial threshold is 0.50.
Set LOCK_VOSK=1 only after installing vosk==0.3.45 and copying
voice/models/vosk-model-small-en-us-0.15. In this mode both enrollment clips
must match the typed phrase. Enroll again to add phrase checks to existing
speaker-only profiles. Whisper is disabled on this path.

Replace the example IP below. The server detects the UIO map at 0x41200000.
Set LOCK_UIO only if you want to require a specific device name. Use a private directory on a
trusted filesystem. The key is stored alongside the database, so protect both.
Use temporary data for NFS demos. Running setup once creates a self-signed
certificate for the board IP. Set the board clock first.

```sh
export LOCK_DIR="$HOME/.lock-data"
# Optional after checking the mapping: export LOCK_UIO=/dev/uio0
export LOCK_ORIGIN=https://192.168.1.50:8443
python arm/setup.py 192.168.1.50
python voice/server.py
```

Enter a fresh admin password at the terminal on each launch. Use a trusted
certificate for the phone browser, replacing cert.pem and key.pem if needed.
The generated certificate alone does not establish browser trust. Use a
private isolated LAN. This single-process lab server lacks production hardening.

Open LOCK_ORIGIN on the phone. Under Manage profiles enter the admin password,
name and a 4–8 digit PIN using 0–3. Record twice and create the profile.
Select it, press the physical buttons and wait 1.5 seconds after the last press.
A correct PIN lights the LEDs for one second. Record when prompted. The FPGA
allows 30 seconds including processing. Check the phone for the actual unlock
bit. Lock and clear or use the four-button chord to relock. Selecting a profile
resets the previous session. Replace updates the named profile with a new PIN
and two recordings. Existing Windows profiles require fresh enrollment.
