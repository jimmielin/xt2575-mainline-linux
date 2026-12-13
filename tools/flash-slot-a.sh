#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# flash-slot-a.sh OUTDIR BOOTN: sync + sysrq-reboot the tablet into fastboot (a plain reboot can hang on a wedged display; the bootloader lands in fastboot after a reboot), restart the ACM capture as $LOGS/mainline-bootN, flash slot A from OUTDIR, boot and log in.
# Needs a root login on the gadget console (acm-login.sh) and the kernel's escape driver, which makes a restart land in fastboot.
T=$(cd "$(dirname "$0")" && pwd)
LOGS=${LOGS:-$(git -C "$(dirname "$0")" rev-parse --show-toplevel)/logs}
mkdir -p "$LOGS"
t=$(ls /dev/serial/by-id/usb-Linux*Gadget* 2>/dev/null) && printf "\nsync; echo b > /proc/sysrq-trigger\n" > $t
for i in $(seq 1 180); do lsusb | grep -q 0e8d:201c && break; sleep 1; done; sleep 2
lsusb | grep -q 0e8d:201c || { echo "no fastboot"; exit 1; }
for pid in $(ps -eo pid=,args= | awk '$2=="bash" && $3 ~ /acm-capture.sh/ {print $1}'); do kill $pid; done
nohup $T/acm-capture.sh $LOGS/mainline-boot$2 14400 >/dev/null 2>&1 &
cd $1 && sha256sum -c --quiet SHA256SUMS && for p in boot vendor_boot dtbo vbmeta; do timeout 60 fastboot flash ${p}_a $p.img 2>&1 | tail -1; done && timeout 20 fastboot reboot
sleep 42; bash $T/acm-login.sh 2>&1 | tail -1
