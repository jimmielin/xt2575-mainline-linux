#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# install-boot.sh OUT: install the kernel, device tree and initramfs of a
# mkimages.sh output directory into the tablet's /boot, where U-Boot (in
# boot_a) boots them through /boot/extlinux/extlinux.conf.
#
#   /boot/xt2575/Image, initramfs.cpio,       the new set
#     mt6835-lenovo-sycamore.dtb
#   /boot/xt2575.prev/...                     the set it replaces
#   /boot/extlinux/extlinux.conf              the entries below
#
# Entries:
#   xt2575       the new set with its own device tree ("fdt" line); U-Boot
#                copies LK's per-boot data (memory size, carve-outs, /chosen,
#                ...) into it before starting the kernel
#   xt2575-lkdt  the new set with LK's device tree (no "fdt" line), as when
#                LK boots the kernel itself; for a device tree that does
#                not boot (the boot menu's "device tree from LK")
#   previous     the set it replaces, with its device tree if it has one
#                (the boot menu's "previous kernel")
# No entry has an "append" line: the kernel gets LK's command line.
# The initramfs is OUT's bring-up initramfs, whose init switches to the
# root filesystem (build with XTROOT=userdata).
#
# U-Boot reads ext4 without replaying the journal, so the files must be
# written back in place, not only committed to the journal: sync, then
# freeze and thaw the root filesystem, which checkpoints the journal.
#
# Environment:
#   T        ssh target (default root@10.42.0.94)
#   DTB      device tree to install (default OUT/mt6835-lenovo-sycamore.dtb,
#            the DTB as built, without the LK overlay)
#   DEFAULT  the entry U-Boot boots (default xt2575)
set -eu
OUT=$1
T=${T:-root@10.42.0.94}
DTB=${DTB:-$OUT/mt6835-lenovo-sycamore.dtb}
DEFAULT=${DEFAULT:-xt2575}
DTBNAME=mt6835-lenovo-sycamore.dtb
case $DEFAULT in
xt2575|xt2575-lkdt|previous) ;;
*) echo "DEFAULT must be xt2575, xt2575-lkdt or previous" >&2; exit 1 ;;
esac
[ -f "$DTB" ] || { echo "no device tree: $DTB" >&2; exit 1; }
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
lz4 -q -d "$OUT/Image.lz4" "$tmp/Image"

# The current set becomes "previous"; give that entry an fdt line only if
# the set has a device tree (sets installed before device trees did not).
# With no current set, "previous" is a copy of the new one.
prev_fdt=
if ssh "$T" "[ -f /boot/xt2575/$DTBNAME ] || [ ! -d /boot/xt2575 ]"; then
	prev_fdt="	fdt /boot/xt2575.prev/$DTBNAME"
fi

cat > "$tmp/extlinux.conf" <<EOF
# Written by mainline/bootloader/install-boot.sh. Read by U-Boot from the
# root filesystem. No append lines: the kernel gets LK's command line.
# An entry with an fdt line boots with that device tree, into which U-Boot
# copies LK's per-boot data; one without boots with LK's device tree.
# Boot the default after 1 s (timeout is in tenths of a second; without
# one, U-Boot's menu waits for a choice forever).
default $DEFAULT
prompt 0
timeout 10
menu title moto pad 2026

label xt2575
	menu label Linux (xt2575)
	kernel /boot/xt2575/Image
	initrd /boot/xt2575/initramfs.cpio
	fdt /boot/xt2575/$DTBNAME

label xt2575-lkdt
	menu label Linux (xt2575, device tree from LK)
	kernel /boot/xt2575/Image
	initrd /boot/xt2575/initramfs.cpio

label previous
	menu label Linux (previous)
	kernel /boot/xt2575.prev/Image
	initrd /boot/xt2575.prev/initramfs.cpio
$prev_fdt
EOF
ssh "$T" 'set -e; cd /boot; rm -rf xt2575.new; mkdir -p xt2575.new extlinux'
ssh "$T" 'cat > /boot/xt2575.new/Image' < "$tmp/Image"
ssh "$T" 'cat > /boot/xt2575.new/initramfs.cpio' < "$OUT/vendor_ramdisk.cpio"
ssh "$T" "cat > /boot/xt2575.new/$DTBNAME" < "$DTB"
ssh "$T" 'cat > /boot/extlinux/extlinux.conf.new' < "$tmp/extlinux.conf"
ssh "$T" 'set -e; cd /boot
	if [ -d xt2575 ]; then rm -rf xt2575.prev; mv xt2575 xt2575.prev; fi
	mv xt2575.new xt2575
	[ -d xt2575.prev ] || cp -a xt2575 xt2575.prev
	mv extlinux/extlinux.conf.new extlinux/extlinux.conf
	sync; fsfreeze -f /; fsfreeze -u /
	ls -la /boot/xt2575 /boot/xt2575.prev; sha256sum /boot/xt2575/*'
sha256sum "$tmp/Image" "$OUT/vendor_ramdisk.cpio" "$DTB"
