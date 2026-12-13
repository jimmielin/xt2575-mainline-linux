#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# tc.sh <timeout> <cmd...>: send a command to the tablet console, wait for an end marker in the capture, print the output.
# Reads the newest acm-capture.sh log in LOGS (default: logs/ at the top of this git repository).
LOGS=${LOGS:-$(git -C "$(dirname "$0")" rev-parse --show-toplevel)/logs}
to=$1; shift
log=$(ls -t "$LOGS"/mainline-boot*.tty | head -1)
m=M$RANDOM$RANDOM
start=$(stat -c %s "$log")
t=$(ls /dev/serial/by-id/usb-Linux*Gadget* | head -1)
printf '\n%s; echo %sEND\n' "$*" "$m" > "$t"
for i in $(seq 1 $((to*5))); do
  tail -c +$((start+1)) "$log" | grep -q "^${m}END" && break
  sleep 0.2
done
tail -c +$((start+1)) "$log" | sed -e 's/\x1b\][^\\]*\\//g' -e 's/\x1b\[[?0-9;]*[a-zA-Z]//g' | tr -d '\r' | grep -v "echo ${m}END"
