#!/bin/sh
# Run inside the configured PetaLinux project on the Linux build host.
set -eu
test -d project-spec || { echo "Run in the PetaLinux project root"; exit 1; }
petalinux-boot jtag --fpga --kernel "$@"
