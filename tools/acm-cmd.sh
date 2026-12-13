#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Send one command line to the bring-up init's shell over the USB serial
# gadget. Its output arrives on the same port, so run acm-capture.sh
# alongside to record it.
# Usage: acm-cmd.sh <command...>
set -eu
t=$(ls /dev/serial/by-id/usb-Linux*Gadget* 2>/dev/null | head -1)
[ -n "$t" ] || { echo "no gadget serial port" >&2; exit 1; }
# The leading newline ends any partial line already in the shell's input
# (e.g. log text the host echoed back before the capture made the port raw).
printf '\n%s\n' "$*" > "$t"
