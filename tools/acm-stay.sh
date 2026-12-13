#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Keep the next boot in the bring-up shell: wait for the gadget's serial
# port to (re)appear and send "stay" a few times during init's xtroot= window
# (10 s). Run it before "fastboot reboot" or before the forced restart.
# If a port is already up, waits for it to go away first. Gives up after
# 10 minutes. Prints "sent stay at HH:MM:SS".
end=$((SECONDS + 600))
while [ $SECONDS -lt $end ] && ls /dev/serial/by-id/usb-Linux*Gadget* >/dev/null 2>&1; do sleep 0.5; done
while [ $SECONDS -lt $end ]; do
	t=$(ls /dev/serial/by-id/usb-Linux*Gadget* 2>/dev/null | head -1)
	if [ -n "$t" ]; then
		for i in 1 2 3 4 5 6 7 8; do printf '\nstay\n' > "$t" 2>/dev/null; sleep 0.7; done
		echo "sent stay at $(date +%T)"; exit 0
	fi
	sleep 0.3
done
echo "gave up"; exit 1
