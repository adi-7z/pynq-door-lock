#!/usr/bin/env bash
# Run as a normal user on x86-64 Linux. Keep the build on the Linux filesystem.
set -euo pipefail
src=$(cd "$(dirname "$0")" && pwd)
dest="$src/../../fpga/build/arm"
version=2025.02.19
work="${HOME}/pynq-lock-linux"
export PATH=/usr/local/bin:/usr/bin:/bin
[[ $(uname -s) == Linux && $(uname -m) == x86_64 && $EUID != 0 && "$work" != *" "* ]] ||
    { echo "Use a non-root x86-64 Linux account with a space-free home directory."; exit 1; }
for cmd in curl tar make gcc g++ dtc python3 cpio rsync unzip bc bison flex; do
    command -v "$cmd" >/dev/null || { echo "Missing $cmd. See arm/README.md"; exit 1; }
done
mkdir -p "$work" "$dest"
cd "$work"
if [[ ! -f buildroot-$version/Makefile ]]; then
    curl --fail --location --retry 3 "https://buildroot.org/downloads/buildroot-$version.tar.xz" -o source.tar.xz
    tar -xJf source.tar.xz
fi
cd "buildroot-$version"
mkdir -p lock/overlay/opt/lock
cp "$src"/{defconfig,kernel.fragment,door.dts} lock/
cp "$src/../../voice/axi_interface.py" "$src/verify.py" lock/overlay/opt/lock/
make BR2_DEFCONFIG="$PWD/lock/defconfig" defconfig
for symbol in BR2_TARGET_ROOTFS_INITRAMFS BR2_PACKAGE_PYTHON3 BR2_LINUX_KERNEL_ZIMAGE BR2_ARM_EABIHF; do
    grep -qx "$symbol=y" .config || { echo "Missing $symbol"; exit 1; }
done
make BR2_JLEVEL="${JOBS:-4}"
linux=$(find output/build -maxdepth 1 -type d -name 'linux-[0-9]*' -print -quit)
test -n "$linux"
for symbol in CONFIG_ARCH_ZYNQ CONFIG_UIO_PDRV_GENIRQ CONFIG_SERIAL_XILINX_PS_UART_CONSOLE; do
    grep -qx "$symbol=y" "$linux/.config" || { echo "Missing $symbol"; exit 1; }
done
grep -q '^CONFIG_INITRAMFS_SOURCE="[^"]' "$linux/.config"
test -x output/target/usr/bin/python3
cpp -nostdinc -undef -D__DTS__ -x assembler-with-cpp -I "$linux/arch/arm/boot/dts/xilinx" -I "$linux/include" lock/door.dts |
    dtc -I dts -O dtb -o output/images/door.dtb -
cp output/images/{zImage,door.dtb} "$dest/"
echo "Linux image and device tree ready in $dest"
