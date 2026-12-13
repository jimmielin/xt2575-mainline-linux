#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Runs one mtkclient command through the device's preloader with Lenovo's
# official download agent, relaunching until the output matches a success
# pattern or 15 minutes pass. Output streams to $LOGS/mtkclient-writes.log
# (default: logs/ at the top of this git repository).
#
# The preloader only answers a host for a few seconds per boot, so start this
# first, then reset the device (hold Power ~10 s). One write per session: with
# this DA, mtkclient fails on any command after a write in the same session,
# and re-attaching to a DA left running does not work reliably; reset again
# between sessions. Several reads in one session are fine.
#
# Usage: mtk-session.sh '<success regex>' <mtk.py args...>
#   mtk-session.sh '^Wrote .*range' wo 0x37c00000 0x9000000 out/slotA-boot-range.img
#   mtk-session.sh '^Wrote .*vbmeta' w vbmeta_a out/vbmeta.img
#   mtk-session.sh 'Dumped' r expdb expdb.bin
# mtkclient (bkerler/mtkclient, as mtkclient/) and its venv (as mtkvenv/) live
# in work/tools/ (MTK_TOOLS). The download agent is the stock firmware
# package's download_agent/ directory, DA_BR.bin and da.auth (MTK_DA).
set -u
ok=$1; shift
deadline=$((SECONDS + 900))
repo=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
tools=${MTK_TOOLS:-$repo/work/tools}
DA=${MTK_DA:-$repo/stock/pkg-image/download_agent}
LOGS=${LOGS:-$repo/logs}
mkdir -p "$LOGS"
L=$LOGS/mtkclient-writes.log
args=()
for a in "$@"; do
	# mtkclient runs from its own directory, so make file arguments absolute.
	if [ -e "$a" ]; then args+=("$(realpath "$a")"); else args+=("$a"); fi
done
set -- "${args[@]}"
cd "$tools/mtkclient"
while [ $SECONDS -lt $deadline ]; do
	echo "== $(date -Is) mtk.py $*" >> "$L"
	start=$(wc -l < "$L")
	timeout 300 "$tools/mtkvenv/bin/python" mtk.py "$@" \
		--loader "$DA/DA_BR.bin" --auth "$DA/da.auth" --stock 2>&1 |
		stdbuf -oL tr '\r' '\n' |
		grep --line-buffered -vE '^\.*$|^DeviceClass$|Hint|Power off|For brom|For preloader|If it is already|^$|^Preloader - |Progress' >> "$L"
	if tail -n +"$start" "$L" | grep -qE "$ok"; then
		echo "OK: $(tail -n +"$start" "$L" | grep -E "$ok" | tail -1)"
		exit 0
	fi
	sleep 1
done
echo "FAILED (deadline): mtk.py $*"; exit 1
