#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Builds the XT2575 mainline bring-up image set for slot A. Sources live next
# to this script; the kernel clone and all outputs live in work/mainline/
# (gitignored), WORK overrides that.
#   out/boot.img        kernel (Image.lz4), AVB hash footer, 64 MiB partition
#   out/vendor_boot.img DTB (DT table), bring-up ramdisk (init, USB modules,
#                       busybox if present), vendor cmdline, footer
#   out/dtbo.img        placeholder overlay (LK halts if the vendor one fails)
#   out/vbmeta.img      AOSP test key; hash descriptors for boot, vendor_boot,
#                       dtbo and the unchanged LineageOS init_boot
#   out/slotA-boot-range.img  boot_a + vendor_boot_a + init_boot_a + dtbo_a,
#                       which are contiguous on flash (0x37c00000, 0x9000000),
#                       for a single mtkclient "wo" write
# init_boot_a stays as it is: LK requires it, and appends its ramdisk after
# ours (rdinit= picks our init).
#
# Usage: [DTB=path/to.dtb] [OUT=dir] [XTROOT=partname] ./mkimages.sh [xthold-seconds]
#   LINUX is the kernel tree (branch xt2575-mainline), BUILD its O= directory.
#   The AOSP tools come from an AOSP or LineageOS checkout (LINEAGE), or each
#   from its own path: MKBOOTIMG (system/tools/mkbootimg), MKDTBOIMG
#   (system/libufdt/utils/src), AVBTOOL and AVBKEY (external/avb).
#   INIT_BOOT is the image on init_boot_a, unchanged: vbmeta carries its hash.
#   DTB overrides the kernel-built board DTB (e.g. a diagnostic DTB).
#   XTROOT makes init switch to the ext4 root filesystem on that GPT
#   partition (e.g. userdata) after a short wait for "stay".
# AVB salts are fixed, so unchanged inputs give byte-identical images and a
# partial reflash can keep the other partitions.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
WORK=${WORK:-$(cd "$HERE/.." && pwd)/work/mainline}
LINUX=${LINUX:-$WORK/linux}
BUILD=${BUILD:-$WORK/build}
OUT=${OUT:-$WORK/out}
LINEAGE=${LINEAGE:-$HOME/devel/xt2415v/lineage}
MKBOOTIMG=${MKBOOTIMG:-$LINEAGE/system/tools/mkbootimg/mkbootimg.py}
MKDTBOIMG=${MKDTBOIMG:-$LINEAGE/system/libufdt/utils/src/mkdtboimg.py}
AVBTOOL=${AVBTOOL:-$LINEAGE/external/avb/avbtool.py}
AVBKEY=${AVBKEY:-$LINEAGE/external/avb/test/data/testkey_rsa4096.pem}
INIT_BOOT=${INIT_BOOT:-$WORK/slotA-bootset/init_boot.img}
for f in "$LINUX/Makefile" "$MKBOOTIMG" "$MKDTBOIMG" "$AVBTOOL" "$AVBKEY" "$INIT_BOOT"; do
	[ -f "$f" ] || { echo "missing: $f (see the usage notes at the top)" >&2; exit 1; }
done
# Static aarch64 busybox for an interactive shell in the ramdisk (optional;
# skipped if absent). Taken from Fedora's busybox-1.38.0-1.fc44.aarch64.rpm
# (rpm sha256 87fd40b5...3d01), /usr/bin/busybox; pinned by hash.
BUSYBOX=${BUSYBOX:-$WORK/dl-busybox/x/usr/bin/busybox}
BUSYBOX_SHA256=6f31f09c57794945a357a457dd65a220e1939a1e6445611436546a44dec40252
HOLD=${1:-120}
XTROOT=${XTROOT:-}

# Partition sizes on this device (slot A).
BOOT_SIZE=$((64 * 1024 * 1024))
VENDOR_BOOT_SIZE=$((64 * 1024 * 1024))
DTBO_SIZE=$((8 * 1024 * 1024))

# Appended by LK to its own bootargs. bootopt= is required: LK uses it to
# decide how to enter the kernel (64-bit, via the secure monitor).
VENDOR_CMDLINE="bootopt=64S3,32N2,64N2 rdinit=/xt2575/init printk.devkmsg=on"
# ramoops keeps its default 4 KiB record size: that is what Android uses, and
# the record size moves the console zone, so a different value would make
# Android and this kernel overwrite each other's console logs.
VENDOR_CMDLINE+=" fbcon=font:TER16x32"
# Unused clocks are gated at the end of boot: the display keeps its clocks
# through the framebuffer node (power domain and backlight PWM), and the
# bus/firmware clocks are critical in the clock driver.
# pd_ignore_unused only stops genpd's late-initcall sweep; genpd's
# sync_state still powers off domains without consumers once the power
# controller's consumers have probed.
VENDOR_CMDLINE+=" pd_ignore_unused"
# The gadget's mass-storage LUN starts empty; the shell attaches a block
# device to it (lun0/file in sysfs) when the host should see one. The
# composite gadget keeps the USB IDs of the serial-only gadget used before
# (0525:a4a7), which the host's udev rule matches for tty access and for
# keeping ModemManager off the console port.
VENDOR_CMDLINE+=" g_multi.removable=1 g_multi.idVendor=0x0525 g_multi.idProduct=0xa4a7"
VENDOR_CMDLINE+=" sysctl.kernel.panic_on_rcu_stall=1 mtk_lk_fb_nomap xthold=$HOLD"
[ -n "$XTROOT" ] && VENDOR_CMDLINE+=" xtroot=$XTROOT"
# Extra kernel arguments for one-off experiments (e.g. initcall_blacklist=...).
[ -n "${XTEXTRA:-}" ] && VENDOR_CMDLINE+=" $XTEXTRA"

mkdir -p "$OUT"

echo "== kernel"
make -s -C "$LINUX" O="$BUILD" ARCH=arm64 LLVM=1 \
	KCONFIG_ALLCONFIG=arch/arm64/configs/xt2575_bringup.config allnoconfig
make -s -C "$LINUX" O="$BUILD" ARCH=arm64 LLVM=1 -j"$(nproc)" \
	Image modules mediatek/mt6835-lenovo-sycamore.dtb
lz4 -q -f -l -12 --favor-decSpeed "$BUILD/arch/arm64/boot/Image" "$OUT/Image.lz4"

echo "== DTB and dtbo"
DTB=${DTB:-$BUILD/arch/arm64/boot/dts/mediatek/mt6835-lenovo-sycamore.dtb}
echo "DTB: $DTB"
# The upstream DTB lacks the SCP/VCP/EMI nodes that LK halts without; merge
# them in from the local overlay (see dtbo/sycamore-lk.dtso).
dtc -@ -q -I dts -O dtb -o "$OUT/sycamore-lk.dtbo" "$HERE/dtbo/sycamore-lk.dtso"
fdtoverlay -i "$DTB" -o "$OUT/mt6835-lenovo-sycamore-lk.dtb" "$OUT/sycamore-lk.dtbo"
DTB=$OUT/mt6835-lenovo-sycamore-lk.dtb
echo "DTB with the LK nodes: $DTB"
python3 "$MKDTBOIMG" create "$OUT/vendor_dtb.img" --page_size=2048 "$DTB"
# LK takes the DTB size as (vendor_boot dtb section length - 64), i.e. the
# section minus the DT table header and its single entry, and libufdt then
# requires that to equal the DTB's own totalsize exactly, or LK asserts
# (mt_boot.c:698, "Bad fdt size"). mkdtboimg pads the file to page_size, so
# cut it back to the table's total_size, as the stock image is.
python3 - "$OUT/vendor_dtb.img" <<'EOF'
import struct, sys
path = sys.argv[1]
b = open(path, 'rb').read()
magic, total, _, _, count, _, _, _ = struct.unpack('>8I', b[:32])
dt_size, dt_off = struct.unpack('>2I', b[32:40])
fdt_total = struct.unpack('>I', b[dt_off + 4:dt_off + 8])[0]
assert magic == 0xd7b7ab1e and count == 1, 'unexpected DT table'
b = b[:total]
assert len(b) - 64 == dt_size == fdt_total, (len(b), dt_size, fdt_total)
open(path, 'wb').write(b)
print(f'vendor DT table: {len(b)} bytes, DTB totalsize {fdt_total}')
EOF
dtc -@ -q -I dts -O dtb -o "$OUT/xt2575-dtbo.dtbo" "$HERE/dtbo/xt2575-dtbo.dts"
python3 "$MKDTBOIMG" create "$OUT/dtbo.img" --page_size=2048 "$OUT/xt2575-dtbo.dtbo"

echo "== ramdisk"
clang --target=aarch64-linux-gnu -O2 -Wall -Wextra -Werror -ffreestanding \
	-fno-stack-protector -fno-builtin -nostdlib -static -fno-pic \
	-fuse-ld=lld -Wl,-e,_start -Wl,--build-id=none -Wl,-no-pie \
	-o "$OUT/init" "$HERE/initramfs/init.c"
rm -rf "$OUT/ramdisk-root"
install -D -m 0755 "$OUT/init" "$OUT/ramdisk-root/xt2575/init"
# The USB hardware drivers, loaded by init once it has checked the clocks;
# the UFS host drivers, loaded by init for xtroot= or by hand ("ufs" in
# ash); the SPMI controller and PMIC core, loaded by hand ("pmic" in ash)
# while the PMIC is brought up. Only modules of the current configuration
# (modules.order) are taken: a driver now built in leaves its old .ko behind.
for ko in drivers/phy/mediatek/phy-mtk-tphy.ko drivers/usb/mtu3/mtu3.ko \
	drivers/ufs/core/ufshcd-core.ko drivers/ufs/host/ufshcd-pltfrm.ko \
	drivers/ufs/host/ufs-mediatek.ko \
	drivers/spmi/spmi.ko drivers/spmi/spmi-devres.ko \
	drivers/base/regmap/regmap-spmi.ko drivers/spmi/spmi-mtk-pmif.ko \
	drivers/mfd/mt6377.ko drivers/regulator/mt6377-regulator.ko \
	drivers/input/keyboard/mtk-pmic-keys.ko; do
	grep -qx "${ko%.ko}.o" "$BUILD/modules.order" || continue
	install -D -m 0644 "$BUILD/$ko" "$OUT/ramdisk-root/xt2575/modules/${ko##*/}"
	llvm-strip --strip-debug "$OUT/ramdisk-root/xt2575/modules/${ko##*/}"
done
if [ -f "$BUSYBOX" ]; then
	echo "$BUSYBOX_SHA256  $BUSYBOX" | sha256sum -c --quiet
	install -D -m 0755 "$BUSYBOX" "$OUT/ramdisk-root/bin/busybox"
	install -D -m 0644 "$HERE/initramfs/profile" "$OUT/ramdisk-root/etc/profile"
else
	echo "no busybox at $BUSYBOX; ramdisk without it"
fi
# The touch controller's firmware. The chip has no flash for it: the driver
# downloads it at every power-up, first at probe, before the root filesystem
# is mounted. Extracted from the stock vendor partition (/firmware); kept out
# of this repository.
TOUCH_FW=${TOUCH_FW:-$WORK/firmware/himax_boe_fw.bin}
if [ -f "$TOUCH_FW" ]; then
	install -D -m 0644 "$TOUCH_FW" "$OUT/ramdisk-root/lib/firmware/${TOUCH_FW##*/}"
else
	echo "no touch firmware at $TOUCH_FW; ramdisk without it"
fi
# The speaker amplifiers' register sequences (ACF), loaded when the sound
# card binds at boot. Also from the stock vendor partition (/firmware).
AMP_FW=${AMP_FW:-$WORK/firmware/aw87xxx_acf.bin}
if [ -f "$AMP_FW" ]; then
	install -D -m 0644 "$AMP_FW" "$OUT/ramdisk-root/lib/firmware/${AMP_FW##*/}"
else
	echo "no amplifier firmware at $AMP_FW; ramdisk without it"
fi
(cd "$OUT/ramdisk-root" && find . | LC_ALL=C sort |
	cpio -o -H newc -R 0:0 --quiet) > "$OUT/vendor_ramdisk.cpio"

echo "== boot images"
python3 "$MKBOOTIMG" --header_version 4 --os_version 17.0.0 \
	--os_patch_level 2026-11 --kernel "$OUT/Image.lz4" --cmdline '' \
	--output "$OUT/boot.img"
python3 "$MKBOOTIMG" --header_version 4 --pagesize 0x1000 --base 0 \
	--kernel_offset 0x40000000 --ramdisk_offset 0x66f00000 \
	--tags_offset 0x47c80000 --dtb_offset 0x47c80000 \
	--vendor_cmdline "$VENDOR_CMDLINE" --board '' --dtb "$OUT/vendor_dtb.img" \
	--ramdisk_type 1 --ramdisk_name '' \
	--vendor_ramdisk_fragment "$OUT/vendor_ramdisk.cpio" \
	--vendor_boot "$OUT/vendor_boot.img"

echo "== AVB"
salt() { printf 'xt2575-%s' "$1" | sha256sum | cut -c1-64; }
python3 "$AVBTOOL" add_hash_footer --image "$OUT/boot.img" \
	--partition_size $BOOT_SIZE --partition_name boot \
	--salt "$(salt boot)"
python3 "$AVBTOOL" add_hash_footer --image "$OUT/vendor_boot.img" \
	--partition_size $VENDOR_BOOT_SIZE --partition_name vendor_boot \
	--salt "$(salt vendor_boot)"
python3 "$AVBTOOL" add_hash_footer --image "$OUT/dtbo.img" \
	--partition_size $DTBO_SIZE --partition_name dtbo \
	--salt "$(salt dtbo)"
python3 "$AVBTOOL" make_vbmeta_image --output "$OUT/vbmeta.img" \
	--key "$AVBKEY" --algorithm SHA256_RSA4096 \
	--include_descriptors_from_image "$OUT/boot.img" \
	--include_descriptors_from_image "$OUT/vendor_boot.img" \
	--include_descriptors_from_image "$OUT/dtbo.img" \
	--include_descriptors_from_image "$INIT_BOOT"

echo "== slot A boot range"
cat "$OUT/boot.img" "$OUT/vendor_boot.img" "$INIT_BOOT" "$OUT/dtbo.img" \
	> "$OUT/slotA-boot-range.img"
test "$(stat -c %s "$OUT/slotA-boot-range.img")" -eq $((0x9000000))

(cd "$OUT" && sha256sum boot.img vendor_boot.img dtbo.img vbmeta.img \
	slotA-boot-range.img > SHA256SUMS)
echo "== done: $OUT"
