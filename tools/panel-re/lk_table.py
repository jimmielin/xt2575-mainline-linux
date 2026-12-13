#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Dump an LK LCM_setting_table (u32 cmd, u8 count, u8 params[64], 72-byte
stride) starting at a file offset; 0xfffc = delay (count = ms), 0xfffd = end."""
import sys, struct
d = open(sys.argv[1], 'rb').read(); o = int(sys.argv[2], 0)
while True:
    cmd, n = struct.unpack_from('<IB', d, o)
    if cmd == 0xfffd: print('END'); break
    if cmd == 0xfffc: print('delay %d ms' % n)
    elif cmd > 0xff: print('?? cmd %#x at %#x' % (cmd, o)); break
    else: print(' '.join('%02x' % b for b in bytes([cmd]) + d[o + 5:o + 5 + n]))
    o += 72
