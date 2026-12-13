#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Format the tablet's userdata partition as ext4 and unpack a root filesystem
# tarball into it, from the host, while the bring-up kernel exports the
# partition through its USB mass-storage gadget ("ums /dev/sdcNN" in the
# tablet's shell). Run as root.
#
# Usage: rootfs-populate.sh <host-disk> <expected-512-byte-sectors> <tarball>
#   e.g. rootfs-populate.sh /dev/sda 222691264 ArchLinuxARM-aarch64-latest.tar.gz
#
# The target must be the gadget's disk (vendor "Linux", model
# "File-Stor Gadget"), have exactly the expected size (the partition's size
# as the tablet reports it in /sys/class/block/<part>/size) and must not be
# mounted; anything else is refused before the first write.
#
# After unpacking, the files in ../rootfs-overlay (OVERLAY overrides) are
# copied over the root filesystem, owned by root: the USB serial login, the
# unit that tells the bring-up init the boot succeeded, hostname, USB network.
# OVERLAY_ONLY=1 skips formatting and unpacking and only applies the overlay.
set -euo pipefail
dev=${1:?host disk, e.g. /dev/sda}; want=${2:?expected size in 512-byte sectors}
tarball=${3:?root filesystem tarball}
label=${LABEL:-xt2575-root}
overlay=${OVERLAY:-$(cd "$(dirname "$0")/.." && pwd)/rootfs-overlay}
[ -d "$overlay" ] || { echo "$overlay: no overlay directory" >&2; exit 1; }

[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
[ -b "$dev" ] || { echo "$dev: not a block device" >&2; exit 1; }
[ -r "$tarball" ] || { echo "$tarball: not readable" >&2; exit 1; }
name=$(basename "$(readlink -f "$dev")")
sys=/sys/block/$name
[ -d "$sys/device" ] || { echo "$dev: not a whole disk" >&2; exit 1; }
vendor=$(tr -s ' ' < "$sys/device/vendor" | sed 's/ $//')
model=$(tr -s ' ' < "$sys/device/model" | sed 's/ $//')
size=$(cat "$sys/size")
echo "$dev: vendor '$vendor', model '$model', $size sectors ($((size / 2048)) MiB)"
[ "$vendor" = Linux ] && [ "$model" = "File-Stor Gadget" ] ||
	{ echo "refusing: not the USB mass-storage gadget" >&2; exit 1; }
[ "$size" = "$want" ] ||
	{ echo "refusing: size $size != expected $want" >&2; exit 1; }
if lsblk -nro MOUNTPOINTS "$dev" | grep -q .; then
	echo "refusing: $dev (or a partition on it) is mounted" >&2; exit 1
fi

start=$SECONDS
if [ "${OVERLAY_ONLY:-0}" != 1 ]; then
	read -r -p "Format $dev as ext4 (label $label) and unpack $(basename "$tarball")? Type YES: " ok
	[ "$ok" = YES ] || { echo "aborted"; exit 1; }
	# Lazy inode-table initialisation keeps mkfs fast over USB; the
	# tablet's kernel finishes it in the background after the first mount.
	mkfs.ext4 -q -L "$label" -E lazy_itable_init=1,lazy_journal_init=1 "$dev"
fi
mnt=$(mktemp -d)
mount "$dev" "$mnt"
trap 'umount "$mnt" 2>/dev/null; rmdir "$mnt"' EXIT
if [ "${OVERLAY_ONLY:-0}" != 1 ]; then
	bsdtar -xpf "$tarball" -C "$mnt"
	echo "unpacked in $((SECONDS - start)) s"
fi
[ -x "$mnt/usr/lib/systemd/systemd" ] || { echo "no systemd on $dev?" >&2; exit 1; }
tar -C "$overlay" --owner=0 --group=0 -cf - . | tar -C "$mnt" -xpf - --no-same-owner
echo "overlay applied from $overlay; syncing"
sync -f "$mnt"
df -h "$mnt"
umount "$mnt"
echo "done in $((SECONDS - start)) s; $dev is unmounted"
