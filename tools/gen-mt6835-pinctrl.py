#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Generate a mainline-style MT6835 pinctrl driver from MediaTek's vendor one.

usage: gen-mt6835-pinctrl.py <vendor-dir> <linux-tree> <vendor-dts>

<vendor-dir> holds pinctrl-mt6835.c, pinctrl-mtk-mt6835.h and
mt6835-pinfunc.h from the Motorola vegas26 kernel. The pinmux macros go to
arch/arm64/boot/dts/mediatek/mt6835-pinfunc.h, next to the DTS that use
them (as for MT6858 and MT6878), under the vendor header's GPL-2.0 and
attribution, as do the driver tables. The vendor driver is already a
"paris" pinctrl driver, so the generator only adapts it:

  - the register field tables are copied as they are, except the vendor-only
    "enhanced drive" (DRV_EH) table and the empty RSEL table;
  - pins use mainline's MTK_PIN() with a drive group derived from the width
    of each pin's DRV field (3 bits: 2-16 mA, 2 bits: 2-8 mA);
  - the vendor pull-type codes map onto mainline's MTK_PULL_* types; code 9
    (PU/PD plus RSEL) becomes plain PU/PD because no RSEL registers are
    described;
  - EINT: the vendor describes it in a separate "mediatek,mt6983-eint" node
    whose "mediatek,pins" lists <eint instance index debounce> tuples; the
    instances are its register blocks in reg order (W, E, S, C). Mainline
    takes the EINT blocks as the reg entries after the pin controller's, so
    the same order and instance numbers carry over. EINT numbers without a
    tuple get an out-of-range instance, which mainline skips;
  - the vendor's EINT-only virtual pins (193-212) carry interrupts of
    internal blocks (EINT 209 is the SPMI PMIC interrupt request). They
    become pins whose only function is unnamed: mainline's common code
    treats such pins as virtual GPIOs and skips the pin configuration
    steps when one is used as an interrupt. The pull type table is sized
    to all pins; the virtual ones have no pull (type 0).

The output is ordinary source to be reviewed and edited; rerunning
overwrites it.
"""
import os
import re
import sys

vdir, linux, vdts = sys.argv[1], sys.argv[2], sys.argv[3]

# The tables are MediaTek's; every output keeps the vendor files' attribution.
VENDOR_PINCTRL = ' * Copyright (C) 2022 MediaTek Inc.\n * Author: Will Shiu <Will.Shiu@mediatek.com>\n'
# The converted driver tables also carry the porter's copyright.
PORTER = ' * Copyright (c) 2026 Haipeng Lin <jimmie.lin@gmail.com>\n'
csrc = open(os.path.join(vdir, 'pinctrl-mt6835.c')).read()
hsrc = open(os.path.join(vdir, 'pinctrl-mtk-mt6835.h')).read()
fsrc = open(os.path.join(vdir, 'mt6835-pinfunc.h')).read()

# Vendor reg-names are gpio, iocfg_lm, ...; mainline bindings use base, lm, ...
BASES = ['base', 'lm', 'rb', 'bl', 'bm', 'br', 'lt', 'rm', 'rt']
ADDRS = [0x10005000, 0x11b10000, 0x11c40000, 0x11d10000, 0x11d30000,
         0x11d40000, 0x11e30000, 0x11eb0000, 0x11ec0000]

ranges = {}
for m in re.finditer(r'static const struct mtk_pin_field_calc mt6835_pin_(\w+)_range\[\] = \{(.*?)\};',
                     csrc, re.S):
    entries = re.findall(r'(PINS?_FIELD_BASE\([^)]*\))', m.group(2))
    ranges[m.group(1)] = entries

KEEP = ['mode', 'dir', 'di', 'do', 'smt', 'ies', 'pu', 'pd', 'drv', 'pupd', 'r0', 'r1']
for k in KEEP:
    assert ranges.get(k), k

# drive group per pin from the DRV field width
drv_bits = {}
for e in ranges['drv']:
    a = [int(x.strip(), 0) for x in e[e.index('(') + 1:-1].split(',')]
    s, t, bits = a[0], a[1], a[6]
    for p in range(s, t + 1):
        drv_bits[p] = bits
GRP = {3: 'DRV_GRP4', 2: 'DRV_GRP2'}

pull = [int(x) for x in re.findall(r'(\d+) /\* \d+ \*/',
        re.search(r'mt6835_pull_type\[\] = \{(.*?)\};', csrc, re.S).group(1))]
PULL = {1: 'MTK_PULL_PU_PD_TYPE', 4: 'MTK_PULL_PUPD_R1R0_TYPE', 9: 'MTK_PULL_PU_PD_TYPE'}

# ---- pins header ----
body = hsrc[hsrc.index('static const struct mtk_pin_desc mtk_pins_mt6835[] = {'):]
body = body[:body.index('\n};') + 3]
npins = 0


def pin_repl(m):
    global npins
    num = int(m.group(1))
    npins += 1
    return f'MTK_PIN(\n\t\t{num}, {m.group(2)},\n\t\t{m.group(3)},\n\t\t{GRP[drv_bits[num]] if num in drv_bits else 'DRV_FIXED'},'


body, n = re.subn(r'MTK_PIN_NODRV\(\s*(\d+),\s*("[^"]+"),\s*(MTK_EINT_FUNCTION\([^)]*\)),', pin_repl, body)
assert n == 193 and 'MTK_PIN_NODRV' not in body, n


def virt_repl(m):
    global npins
    num, eint_n = int(m.group(1)), int(m.group(2))
    npins += 1
    return (f'\tMTK_PIN(\n\t\t{num}, "GPIO{num}",\n\t\tMTK_EINT_FUNCTION(0, {eint_n}),\n'
            f'\t\tDRV_FIXED,\n\t\tMTK_FUNCTION(0, NULL)\n\t),')


# EINT-only virtual pins: no GPIO behind them, only an interrupt
body, n = re.subn(r'\tMTK_PIN_EINT\((\d+), (\d+)\),', virt_repl, body)
assert n == 20 and npins == 213, (n, npins)
hdr = f'''/* SPDX-License-Identifier: GPL-2.0 */
/*
{VENDOR_PINCTRL}{PORTER} *
 * MediaTek MT6835 pins and their functions, from MediaTek's MT6835 vendor
 * driver.
 */

#ifndef __PINCTRL_MTK_MT6835_H
#define __PINCTRL_MTK_MT6835_H

#include "pinctrl-paris.h"

{body}

#endif /* __PINCTRL_MTK_MT6835_H */
'''
open(os.path.join(linux, 'drivers/pinctrl/mediatek/pinctrl-mtk-mt6835.h'), 'w').write(hdr)

# ---- EINT table ----
dts = open(vdts).read()
em = re.search(r'compatible = "mediatek,mt6983-eint";(.*?)\};', dts, re.S)
ntotal = int(re.search(r'mediatek,total-pin-number = <(0x[0-9a-f]+|\d+)>', em.group(1)).group(1), 0)
cells = [int(x, 0) for x in re.search(r'mediatek,pins = <([^>]*)>', em.group(1)).group(1).split()]
tuples = [cells[i:i + 4] for i in range(0, len(cells), 4)]
EINT_NONE = 0xff
eint = {t[0]: t for t in tuples}
per_inst = {}
for n, inst, idx, db in tuples:
    per_inst.setdefault(inst, []).append(idx)
for inst, idxs in per_inst.items():
    assert sorted(idxs) == list(range(len(idxs))), f'instance {inst} indices not contiguous'

# ---- driver ----
c = ['''// SPDX-License-Identifier: GPL-2.0
/*
''' + VENDOR_PINCTRL + PORTER + ''' *
 * MediaTek MT6835 pin controller.
 *
 * Register layout from MediaTek's MT6835 vendor driver. The pin
 * configuration registers are spread over these bases (reg-names order):
''']
for b, a in zip(BASES, ADDRS):
    c.append(f' *   {b:9s} 0x{a:08x}\n')
c.append(''' * The i_base argument of PIN_FIELD_BASE() indexes this list.
 */

#include <linux/module.h>
#include "pinctrl-mtk-mt6835.h"
#include "pinctrl-paris.h"

#define PIN_FIELD_BASE(s_pin, e_pin, i_base, s_addr, x_addrs, s_bit, x_bits) \\
	PIN_FIELD_CALC(s_pin, e_pin, i_base, s_addr, x_addrs, s_bit, x_bits, \\
		       32, 0)

#define PINS_FIELD_BASE(s_pin, e_pin, i_base, s_addr, x_addrs, s_bit, x_bits) \\
	PIN_FIELD_CALC(s_pin, e_pin, i_base, s_addr, x_addrs, s_bit, x_bits, \\
		       32, 1)

''')
for k in KEEP:
    c.append(f'static const struct mtk_pin_field_calc mt6835_pin_{k}_range[] = {{\n')
    c += [f'\t{e},\n' for e in ranges[k]]
    c.append('};\n\n')
c.append('/* The virtual EINT-only pins at the end have no pull (type 0). */\n')
c.append('static const unsigned int mt6835_pull_type[ARRAY_SIZE(mtk_pins_mt6835)] = {\n')
for i in range(0, len(pull)):
    c.append(f'\t{PULL[pull[i]]}, /* {i} */\n')
c.append('};\n\n')
c.append('/* <eint, instance, index, debounce>; instance %d = no EINT behind this number */\n' % EINT_NONE)
c.append('static struct mtk_eint_pin eint_pins_mt6835[] = {\n')
for n in range(ntotal):
    t = eint.get(n, [n, EINT_NONE, 0, 0])
    c.append(f'\tMTK_EINT_PIN({t[0]}, {t[1]}, {t[2]}, {t[3]}),\n')
c.append('};\n\n')
c.append(f'''static const struct mtk_eint_hw mt6835_eint_hw = {{
	.port_mask = 31,
	.ports     = {max(-(-len(v) // 32) for v in per_inst.values())},
	.ap_num    = {ntotal},
	.db_cnt    = {sum(1 for t in tuples if t[3])},
	.db_time   = debounce_time_mt6878,
}};

''')
c.append('static const char * const mt6835_pinctrl_register_base_names[] = {\n')
c.append('\t' + ', '.join(f'"{b}"' for b in BASES) + ',\n};\n\n')
c.append('''static const struct mtk_pin_reg_calc mt6835_reg_cals[PINCTRL_PIN_REG_MAX] = {
	[PINCTRL_PIN_REG_MODE] = MTK_RANGE(mt6835_pin_mode_range),
	[PINCTRL_PIN_REG_DIR] = MTK_RANGE(mt6835_pin_dir_range),
	[PINCTRL_PIN_REG_DI] = MTK_RANGE(mt6835_pin_di_range),
	[PINCTRL_PIN_REG_DO] = MTK_RANGE(mt6835_pin_do_range),
	[PINCTRL_PIN_REG_SR] = MTK_RANGE(mt6835_pin_dir_range),
	[PINCTRL_PIN_REG_SMT] = MTK_RANGE(mt6835_pin_smt_range),
	[PINCTRL_PIN_REG_IES] = MTK_RANGE(mt6835_pin_ies_range),
	[PINCTRL_PIN_REG_PU] = MTK_RANGE(mt6835_pin_pu_range),
	[PINCTRL_PIN_REG_PD] = MTK_RANGE(mt6835_pin_pd_range),
	[PINCTRL_PIN_REG_DRV] = MTK_RANGE(mt6835_pin_drv_range),
	[PINCTRL_PIN_REG_PUPD] = MTK_RANGE(mt6835_pin_pupd_range),
	[PINCTRL_PIN_REG_R0] = MTK_RANGE(mt6835_pin_r0_range),
	[PINCTRL_PIN_REG_R1] = MTK_RANGE(mt6835_pin_r1_range),
};

static const struct mtk_pin_soc mt6835_data = {
	.reg_cal = mt6835_reg_cals,
	.pins = mtk_pins_mt6835,
	.npins = ARRAY_SIZE(mtk_pins_mt6835),
	.ngrps = ARRAY_SIZE(mtk_pins_mt6835),
	.nfuncs = 8,
	.gpio_m = 0,
	.eint_hw = &mt6835_eint_hw,
	.eint_pin = eint_pins_mt6835,
	.base_names = mt6835_pinctrl_register_base_names,
	.nbase_names = ARRAY_SIZE(mt6835_pinctrl_register_base_names),
	.bias_set_combo = mtk_pinconf_bias_set_combo,
	.bias_get_combo = mtk_pinconf_bias_get_combo,
	.drive_set = mtk_pinconf_drive_set_rev1,
	.drive_get = mtk_pinconf_drive_get_rev1,
	.pull_type = mt6835_pull_type,
};

static const struct of_device_id mt6835_pinctrl_of_match[] = {
	{ .compatible = "mediatek,mt6835-pinctrl", .data = &mt6835_data },
	{ }
};
MODULE_DEVICE_TABLE(of, mt6835_pinctrl_of_match);

static struct platform_driver mt6835_pinctrl_driver = {
	.driver = {
		.name = "mt6835-pinctrl",
		.of_match_table = mt6835_pinctrl_of_match,
		.pm = pm_sleep_ptr(&mtk_paris_pinctrl_pm_ops),
	},
	.probe = mtk_paris_pinctrl_probe,
};

static int __init mt6835_pinctrl_init(void)
{
	return platform_driver_register(&mt6835_pinctrl_driver);
}
arch_initcall(mt6835_pinctrl_init);

MODULE_DESCRIPTION("MediaTek MT6835 Pinctrl Driver");
MODULE_LICENSE("GPL");
''')
open(os.path.join(linux, 'drivers/pinctrl/mediatek/pinctrl-mt6835.c'), 'w').write(''.join(c))

# ---- pinmux macros for the DTS (a copy of the vendor header, like MT6858's) ----
defs = re.findall(r'^#define PINMUX_\S+ \(MTK_PIN_NO\(\d+\) \| \d+\)$', fsrc, re.M)
f = ['/* SPDX-License-Identifier: GPL-2.0-only */\n',
     '/*\n' + VENDOR_PINCTRL + ' */\n\n',
     '#ifndef __MT6835_PINFUNC_H\n',
     '#define __MT6835_PINFUNC_H\n\n',
     '#include <dt-bindings/pinctrl/mt65xx.h>\n']
last = None
for d in defs:
    pin = re.search(r'MTK_PIN_NO\((\d+)\)', d).group(1)
    if pin != last:
        f.append('\n')
        last = pin
    f.append(d + '\n')
f.append('\n#endif /* __MT6835_PINFUNC_H */\n')
open(os.path.join(linux, 'arch/arm64/boot/dts/mediatek/mt6835-pinfunc.h'), 'w').write(''.join(f))
print(f'{npins} pins, {len(defs)} pinmux defines')
