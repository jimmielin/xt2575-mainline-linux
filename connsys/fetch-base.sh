#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Recreate the CONNSYS port tree: fetch MediaTek's connectivity sources as
# published by Motorola (GPL), lay them out as the port's base commit, check
# that its tree hash is the expected one, then apply the patches in
# patches/ with git am. Only the five source directories are fetched: the
# kernel repository is cloned shallow, blobless and sparse.
#
# Usage: fetch-base.sh <new directory>
# Then build against a built xt2575-mainline kernel: BUILD=<kernel O= dir> <dir>/build.sh
set -euo pipefail
dst=${1:?usage: fetch-base.sh <new directory>}
here=$(cd "$(dirname "$0")" && pwd)
[ ! -e "$dst" ] || { echo "$dst exists" >&2; exit 1; }

G=https://github.com/MotorolaMobilityLLC
TAG=MMI-W1WEOS36.48-22-3-3-4-7
# kernel-mtk, branch android-16-release-w1weos36.48-22-3-3-4-7
KMTK=f607eef57fe936e72a7b7d82c00f2b7f34abf58c
BASE_TREE=ad11c81c55fece5d90d6c593d95d9944a6ce77e4

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
for r in common wlan-adaptor wlan-core-gen4m; do
	git clone -q --depth 1 --branch "$TAG" \
		"$G/vendor-mediatek-kernel_modules-connectivity-$r" "$tmp/$r"
done
git init -q "$tmp/kmtk"
git -C "$tmp/kmtk" remote add origin "$G/kernel-mtk"
git -C "$tmp/kmtk" config core.sparseCheckout true
printf '%s\n' /drivers/misc/mediatek/btif/ \
	/drivers/misc/mediatek/connectivity/common/ \
	/drivers/misc/mediatek/connectivity/Makefile \
	> "$tmp/kmtk/.git/info/sparse-checkout"
git -C "$tmp/kmtk" fetch -q --depth 1 --filter=blob:none origin "$KMTK"
git -C "$tmp/kmtk" -c advice.detachedHead=false checkout -q FETCH_HEAD

mkdir -p "$dst"
git -C "$dst" init -q
k=$tmp/kmtk/drivers/misc/mediatek
cp -a "$tmp/common/." "$dst/wmt"
cp -a "$tmp/wlan-adaptor/." "$dst/wlan-adaptor"
cp -a "$tmp/wlan-core-gen4m/." "$dst/gen4m"
# The port leaves out gen4m's dvt/ code; the MT6835 build does not use it.
rm -rf "$dst/gen4m/dvt" "$dst/gen4m/include/dvt"
cp -a "$k/btif" "$dst/btif"
cp -a "$k/connectivity/common" "$dst/connadp"
cp -a "$k/connectivity/Makefile" "$dst/connadp/Makefile.vendor-parent"
rm -rf "$dst"/{wmt,wlan-adaptor,gen4m}/.git
git -C "$dst" add -A
tree=$(git -C "$dst" write-tree)
[ "$tree" = "$BASE_TREE" ] ||
	{ echo "base tree $tree, expected $BASE_TREE" >&2; exit 1; }
git -C "$dst" -c user.name=fetch-base -c user.email=fetch-base@localhost \
	commit -q -m "vendor sources: wmt common, wlan adaptor, gen4m ($TAG), btif + connadp (kernel-mtk ${KMTK:0:12})"
git -C "$dst" -c user.name=fetch-base -c user.email=fetch-base@localhost \
	am -q "$here"/patches/*.patch
echo "$dst: base tree verified, $(ls "$here"/patches/*.patch | wc -l) patches applied"
