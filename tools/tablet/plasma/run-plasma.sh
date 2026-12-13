#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# Start Plasma's Wayland session on mediatek-drm (KMS), rendering with panfrost
# through Mesa's kmsro "mediatek" driver. Card numbers depend on probe order
# (panfrost is also a DRM card), so pick the display card by its driver and
# hand only that one to KWin.
for c in /sys/class/drm/card[0-9]*; do
	case "$c" in *-*) continue ;; esac
	[ "$(basename "$(readlink "$c/device/driver")")" = mediatek-drm ] &&
		export KWIN_DRM_DEVICES=/dev/dri/$(basename "$c")
done
[ -n "$KWIN_DRM_DEVICES" ] || { echo "no mediatek-drm card" >&2; exit 1; }
export LANG=C.UTF-8
# PowerDevil probes every I2C bus for DDC/CI monitors; on this tablet that
# includes the bus of the LCD bias chip. There is no external monitor: skip it.
export POWERDEVIL_NO_DDCUTIL=1
exec /usr/bin/startplasma-wayland
