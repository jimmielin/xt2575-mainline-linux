#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Walk an llvm-objdump -d -r listing of one function and print the panel
command sequence: DSI writes (bytes pulled from the module's .rodata),
delays, GPIO writes, I2C writes and other calls, in program order."""
import re, sys, subprocess
ko, dis, fn = sys.argv[1], sys.argv[2], sys.argv[3]
# .rodata contents
hdr = subprocess.run(['llvm-readelf', '-S', ko], capture_output=True, text=True).stdout
m = re.search(r'\]\s+\.rodata\s+PROGBITS\s+[0-9a-f]+\s+([0-9a-f]+)\s+([0-9a-f]+)', hdr)
off, size = int(m.group(1), 16), int(m.group(2), 16)
ro = open(ko, 'rb').read()[off:off + size]
def cstr(o):
    e = ro.index(b'\0', o); return ro[o:e].decode(errors='replace')
lines = open(dis).read().split('\n')
start = next(i for i, l in enumerate(lines) if l.endswith('<%s>:' % fn))
regs = {}   # register -> ('ro', off) or ('imm', val)
pend = {}   # address -> rodata offset from relocations
out = []
for l in lines[start + 1:]:
    if re.match(r'^[0-9a-f]+ <', l): break
    r = re.match(r'\s+([0-9a-f]+):\s+R_AARCH64_(\w+)\s+(\S+)', l)
    if r:
        kind, sym = r.group(2), r.group(3)
        if kind == 'ADD_ABS_LO12_NC' and sym.startswith('.rodata+'):
            regs[last_dst] = ('ro', int(sym.split('+')[1], 16))
        if kind == 'CALL26':
            a = lambda x: regs.get(x, ('?', None))
            if sym in ('mipi_dsi_generic_write', 'mipi_dsi_dcs_write_buffer'):
                o, n = a('x1')[1], a('w2')[1]
                b = ro[o:o + n] if o is not None and n is not None else None
                out.append('%-6s %s' % ('GEN' if 'generic' in sym else 'DCS',
                           ' '.join('%02x' % c for c in b) if b else '?? %r %r' % (o, n)))
            elif sym == '__const_udelay':
                v = a('w0')[1]
                out.append('udelay %s us' % (round(v / 4295) if v else '?'))
            elif sym == 'gpiod_set_value':
                out.append('gpio %s <- %s' % (regs.get('gpio', '?'), a('w1')[1]))
            elif sym in ('_lcm_i2c_write_bytes', '_lcm_i2c_read_bytes'):
                out.append('%s(0x%x, 0x%x)' % (sym, a('w0')[1] or 0, a('w1')[1] or 0))
            elif sym in ('_printk', '_dev_info'):
                p = a('x1' if sym == '_dev_info' else 'x0')
                if p[0] == 'ro':
                    out.append('  # %s: %r' % (sym, cstr(p[1])[:70]))
            else:
                out.append('call %s' % sym)
            regs = {k: v for k, v in regs.items() if k == 'gpio'}
        continue
    i = re.match(r'\s+([0-9a-f]+):\s+([\w.]+)\s*(.*)', l)
    if not i: continue
    addr, op, args = i.groups(); args = args.split('//')[0].strip()
    a = [x.strip() for x in args.split(',')]
    if op == 'adrp': last_dst = a[0]
    elif op == 'add' and len(a) == 3 and a[2] == '#0x0': last_dst = a[0]
    elif op == 'mov' and a[1].startswith('#'):
        regs[a[0]] = ('imm', int(a[1][1:], 0) & 0xffffffff)
        regs['x' + a[0][1:]] = regs[a[0]]; regs['w' + a[0][1:]] = regs[a[0]]
    elif op == 'mov' and a[1] in ('wzr', 'xzr'):
        regs[a[0]] = ('imm', 0); regs['w' + a[0][1:]] = regs['x' + a[0][1:]] = regs[a[0]]
    elif op == 'movk':
        sh = int(a[2].split('#')[1], 0) if len(a) > 2 else 0
        prev = regs.get(a[0], ('imm', 0))[1] or 0
        regs[a[0]] = ('imm', prev | (int(a[1][1:], 0) << sh)); regs['w' + a[0][1:]] = regs[a[0]]
    elif op == 'ldr' and a[0] == 'x0' and '[x21' in args:
        regs['gpio'] = 'ctx' + args.split('[x21')[1].split(']')[0].replace(', ', '+')
    elif op in ('b', 'cbz', 'cbnz', 'tbz', 'tbnz') or op.startswith('b.'):
        if op.startswith('b.') or op in ('b',):
            tgt = a[-1].split()[0]
            if int(tgt, 16) < int(addr, 16):
                out.append('  # loop back at %s -> %s' % (addr, tgt))
print('\n'.join(out))
