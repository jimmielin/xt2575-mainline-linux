#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Log in as root on the ACM console, waiting for each prompt: login(1) flushes
# type-ahead when it prints "Password:", so a password sent early is lost.
# Reads the newest acm-capture.sh log in LOGS (default: logs/ at the top of
# this git repository); acm-capture.sh must be running.
LOGS=${LOGS:-$(git -C "$(dirname "$0")" rev-parse --show-toplevel)/logs}
L=$(ls -t "$LOGS"/mainline-boot*.tty | head -1); t=$(ls /dev/serial/by-id/usb-Linux*Gadget* | head -1)
s=$(stat -c %s $L); printf '\n' > $t
for i in $(seq 1 20); do tail -c +$((s+1)) $L | grep -aq 'login:' && break; sleep 0.5; done
s=$(stat -c %s $L); printf 'root\n' > $t
for i in $(seq 1 20); do tail -c +$((s+1)) $L | grep -aq 'Password:' && break; sleep 0.5; done
sleep 0.5; printf 'root\n' > $t; sleep 3; tail -c 200 $L | tr -d '\r' | tail -2
