#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# Bring up the MT6835 CONNSYS (Wi-Fi) stack on mainline: the out-of-tree
# MediaTek modules (BTIF, WMT core, Wi-Fi char device, gen4m Wi-Fi driver),
# the WMT bring-up helper that replaces Android's wmt_loader/wmt_launcher,
# and the Wi-Fi power-on request. The firmware is already in DRAM: the
# bootloader loads the connsys_bt partition when the DT has /soc/consys.
set -e
M=/lib/modules/$(uname -r)/extra/connsys
load() { grep -q "^$1 " /proc/modules || insmod $M/$1.ko; }
load btif_drv
load wmt_drv
# wmt-init keeps /dev/stpwmt open for the lifetime of the stack, as the
# Android launcher does; it daemonises through systemd (Type=forking).
/usr/local/bin/wmt-init -k > /run/wmt-init.log 2>&1 &
for i in $(seq 1 50); do
	grep -q 'stp mode: 0' /run/wmt-init.log 2>/dev/null && break
	sleep 0.1
done
grep -q 'stp mode: 0' /run/wmt-init.log
load wmt_chrdev_wifi
load wlan_drv_gen4m_6835
# The Wi-Fi NVRAM record (MAC address, country, TX power and calibration
# tables), a copy of the stock nvdata APCFG/APRDEB/WIFI. Handed over before
# power-on as Android's Wi-Fi HAL does: "WR-BUF:NVRAM" plus the record in a
# single write(); without it the driver runs on defaults and a random MAC.
NV=/etc/connsys/wifi-nvram.bin
if [ -s $NV ]; then
	T=$(mktemp)
	{ printf 'WR-BUF:NVRAM'; cat $NV; } > $T
	dd if=$T of=/dev/wmtWifi bs=16384 count=1 status=none
	rm -f $T
fi
echo 1 > /dev/wmtWifi
