#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Capture the bring-up kernel's USB serial console on the host.
# Logs USB device transitions (MediaTek preloader/fastboot, the serial or composite gadget)
# to <prefix>.usb and the gadget's /dev/ttyACM* output to <prefix>.tty, for
# <seconds> (default 300). The tty is reopened whenever the gadget reappears.
# Usage: acm-capture.sh <prefix> [seconds]
set -u
prefix=$1; dur=${2:-300}
: > "$prefix.usb"; : > "$prefix.tty"
end=$((SECONDS + dur)); prev=""; catpid=""
while [ $SECONDS -lt $end ]; do
	cur=$(lsusb | grep -oE '(0e8d|0525):[0-9a-f]{4}' | sort | tr '\n' ' ')
	if [ "$cur" != "$prev" ]; then
		echo "$(date +%T) [${cur:-none}]" >> "$prefix.usb"; prev=$cur
	fi
	if [ -z "$catpid" ] || ! kill -0 "$catpid" 2>/dev/null; then
		catpid=""
		for t in /dev/serial/by-id/usb-Linux*Gadget*; do
			[ -r "$t" ] || continue
			echo "=== $(date +%T) open $t" >> "$prefix.tty"
			# Open once and go raw at once: data the device had queued
			# arrives as soon as the port opens; a separate stty
			# open/close would throw it away, and until the port is raw
			# the tty layer echoes received data back to the device.
			python3 -I -c '
import os, sys, termios, tty
fd = os.open(sys.argv[1], os.O_RDONLY | os.O_NOCTTY)
tty.setraw(fd)   # before the first byte can be echoed back
a = termios.tcgetattr(fd); a[3] &= ~termios.ECHO; termios.tcsetattr(fd, termios.TCSANOW, a)
out = open(sys.argv[2], "ab", buffering=0)
while True:
    b = os.read(fd, 4096)
    if not b:
        break
    out.write(b)
' "$t" "$prefix.tty" &
			catpid=$!
			break
		done
	fi
	sleep 0.3
done
[ -n "$catpid" ] && kill "$catpid" 2>/dev/null
exit 0
