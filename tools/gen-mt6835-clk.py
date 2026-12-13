#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Generate mainline-style MT6835 clock drivers from MediaTek's vendor driver.

usage: gen-mt6835-clk.py <vendor-clk-dir> <linux-tree>

<vendor-clk-dir> holds clk-mt6835.c, clk-mt6835-bus.c, clk-mt6835-peri.c and
mt6835-clk.h from the Motorola vegas26 kernel (drivers/clk/mediatek and
include/dt-bindings/clock). The tables there use the same mtk clock
framework structures as mainline, so the generator only re-expresses them:

  - the production mux tables (the "#else" branch of MT_CCF_MUX_DISABLE,
    i.e. the variants with gate bits) are used;
  - register macros are resolved to literals;
  - clock IDs are renumbered contiguously per controller and given one
    prefix per controller (CLK_TOP_, CLK_APMIXED_, CLK_VLP_CK_, CLK_IFRAO_,
    CLK_PERAO_);
  - the vendor's "I2C pseudo/dummy" clocks are dropped (they model no
    hardware of their own);
  - fixed factors whose vendor ratio is an approximation of the divider in
    the clock's name (e.g. mainpll_d4_d8 = 43/1375) get the exact divider;
  - clocks that must never be gated (bus, memory, interconnect, always-on
    firmware clocks) are marked CLK_IS_CRITICAL.

The output is ordinary source to be reviewed and edited; rerunning
overwrites it.
"""
import os
import re
import sys

vdir, linux = sys.argv[1], sys.argv[2]
top_src = open(os.path.join(vdir, 'clk-mt6835.c')).read()
bus_src = open(os.path.join(vdir, 'clk-mt6835-bus.c')).read()
peri_src = open(os.path.join(vdir, 'clk-mt6835-peri.c')).read()


def strip_comments(s):
    return re.sub(r'/\*.*?\*/', '', s, flags=re.S)


def defines(src):
    d = {}
    for m in re.finditer(r'^#define\s+(\w+)\s+(0x[0-9A-Fa-f]+|\d+)\s*$', src, re.M):
        d[m.group(1)] = int(m.group(2), 0)
    return d


DEF = defines(top_src)


def block(src, start_pat):
    """Text of the initializer list that follows start_pat."""
    i = src.index(start_pat)
    j = src.index('{', i) + 1
    depth = 1
    k = j
    while depth:
        if src[k] == '{':
            depth += 1
        elif src[k] == '}':
            depth -= 1
        k += 1
    return src[j:k - 1]


def else_branch(text):
    """For '#if X ... #else ... #endif' keep the #else part."""
    if '#if' not in text:
        return text
    return text.split('#else', 1)[1].split('#endif', 1)[0]


def calls(text):
    """Yield (macro, [args]) for top-level macro invocations."""
    text = strip_comments(text)
    i = 0
    while True:
        m = re.compile(r'([A-Z][A-Z0-9_]*)\s*\(').search(text, i)
        if not m:
            return
        name = m.group(1)
        j = m.end()
        depth = 1
        args, cur = [], ''
        while depth:
            c = text[j]
            if c == '(':
                depth += 1
            elif c == ')':
                depth -= 1
                if not depth:
                    break
            if c == ',' and depth == 1:
                args.append(cur.strip())
                cur = ''
            else:
                cur += c
            j += 1
        args.append(cur.strip())
        yield name, [' '.join(a.split()) for a in args]
        i = j + 1


def num(a):
    if a in DEF:
        return DEF[a]
    if a in ('INV_OFS', 'INV_BIT'):
        return -1
    return int(a, 0)


def hexs(v):
    return f'0x{v:03x}' if v >= 0 else str(v)


def parents_arrays(src):
    arr = {}
    for m in re.finditer(r'static const char \* const (\w+)\[\] = \{(.*?)\};', src, re.S):
        arr[m.group(1)] = re.findall(r'"([^"]+)"', m.group(2))
    return arr


PARENTS = parents_arrays(top_src)

# ---------------------------------------------------------------- IDs ----


class Ids:
    def __init__(self, prefix):
        self.prefix = prefix
        self.names = []
        self.map = {}

    def add(self, vendor_id):
        suffix = vendor_id
        for p in ('CLK_TOP_', 'CLK_APMIXED_', 'CLK_VLP_CK_', 'CLK_IFRAOP_',
                  'CLK_IFRAO_', 'CLK_PERAOP_', 'CLK_PERAO_', 'CLK_IMPWS_',
                  'CLK_IMPEN_', 'CLK_IMPS_', 'CLK_IMPC_', 'CLK_'):
            if suffix.startswith(p):
                suffix = suffix[len(p):]
                break
        new = self.prefix + suffix
        assert new not in self.names, new
        self.names.append(new)
        self.map[vendor_id] = new
        return new


top_ids, apmixed_ids = Ids('CLK_TOP_'), Ids('CLK_APMIXED_')
vlp_ids, ifrao_ids, perao_ids = Ids('CLK_VLP_CK_'), Ids('CLK_IFRAO_'), Ids('CLK_PERAO_')
IMP = [('c', 'impc', Ids('CLK_IMPC_')), ('en', 'impen', Ids('CLK_IMPEN_')),
       ('s', 'imps', Ids('CLK_IMPS_')), ('ws', 'impws', Ids('CLK_IMPWS_'))]

# Exact dividers for factors whose vendor ratio approximates the one in the name.
EXACT = {
    'mainpll_d4_d8': (1, 32),
    'mainpll_d4_d16': (1, 64),
    'osc_d16': (1, 16),
}

# Never gate: buses, DRAM/EMI, interconnect and clocks used by always-on
# firmware (SSPM, SCP, MCUPM, SPM resources, the PMIC wrapper, timers).
CRITICAL = {
    'axi_sel', 'axip_sel', 'axi_u_sel', 'bus_aximem_sel', 'mem_sub_sel',
    'mem_subp_sel', 'mem_sub_u_sel', 'emi_546_sel', 'emi_624_sel',
    'mcupm_sel', 'mminfra_sel',
    'vlp_scp_sel', 'vlp_pwrap_ulposc_sel', 'vlp_spmi_p_sel', 'vlp_dvfsrc_sel',
    'vlp_axi_vlp_sel', 'vlp_dbgao_26m_sel', 'vlp_systimer_26m_sel',
    'vlp_sspm_sel', 'vlp_sspm_f26m_sel', 'vlp_srck_sel', 'vlp_sramrc_sel',
    'ifrao_therm', 'ifrao_mem_sub_ck',
}
DROP_NAME = re.compile(r'i2c_(pseudo|dummy)')
# The vendor feeds the imp_iic_wrap gates from per-bus "pseudo" clocks that
# only exist to chain its dummy infra gates; the real source is the i2c mux.
PARENT_RENAME = re.compile(r'^i2c_pseudo\d+_ck$')

# ------------------------------------------------------------ factors ----

factors = []
for name, a in calls(block(top_src, 'static const struct mtk_fixed_factor top_divs[]')):
    assert name == 'FACTOR', name
    vid, cname, parent, mult, div = a
    cname, parent = cname.strip('"'), parent.strip('"')
    if DROP_NAME.search(cname):
        continue
    mult, div = EXACT.get(cname, (int(mult), int(div)))
    factors.append((top_ids.add(vid), cname, parent, mult, div))

# --------------------------------------------------------------- muxes ----


def mux_entries(text, ids):
    out = []
    for name, a in calls(else_branch(text)):
        vid, cname, parr = a[0], a[1].strip('"'), a[2]
        e = {'macro': name, 'id': ids.add(vid), 'name': cname,
             'parents': parr, 'crit': cname in CRITICAL}
        if name == 'MUX_GATE_CLR_SET_UPD':
            e.update(ofs=num(a[3]), set=num(a[4]), clr=num(a[5]), shift=num(a[6]),
                     width=num(a[7]), gate=num(a[8]), upd_ofs=num(a[9]), upd=num(a[10]))
        elif name == 'MUX_CLR_SET_UPD':
            e.update(ofs=num(a[3]), set=num(a[4]), clr=num(a[5]), shift=num(a[6]),
                     width=num(a[7]), upd_ofs=num(a[8]), upd=num(a[9]))
        elif name == 'MUX_CLR_SET':
            e.update(ofs=num(a[3]), set=num(a[4]), clr=num(a[5]), shift=num(a[6]),
                     width=num(a[7]))
        else:
            raise SystemExit(f'unexpected mux macro {name}')
        out.append(e)
    return out


top_muxes = mux_entries(block(top_src, 'static const struct mtk_mux top_muxes[]'), top_ids)
vlp_muxes = mux_entries(block(top_src, 'static const struct mtk_mux vlp_ck_muxes[]'), vlp_ids)

composites = []
for name, a in calls(block(top_src, 'static const struct mtk_composite top_composites[]')):
    if name == 'MUX':
        composites.append(('MUX', top_ids.add(a[0]), a[1].strip('"'), a[2],
                           num(a[3]), num(a[4]), num(a[5])))
    elif name == 'DIV_GATE':
        composites.append(('DIV_GATE', top_ids.add(a[0]), a[1].strip('"'),
                           a[2].strip('"'), num(a[3]), num(a[4]), num(a[5]),
                           num(a[6]), num(a[7])))
    else:
        raise SystemExit(f'unexpected composite macro {name}')

# ---------------------------------------------------------------- PLLs ----

plls = []
for name, a in calls(block(top_src, 'static const struct mtk_pll_data apmixed_plls[]')):
    assert name == 'PLL', name
    (vid, cname, reg, en_reg, en_mask, en_bit, pwr_reg, flags, rstb,
     pd_reg, pd_shift, tuner_reg, tuner_en_reg, tuner_en_bit,
     pcw_reg, pcw_shift, pcwbits) = a
    rstb_v = int(re.match(r'BIT\((\d+)\)', rstb).group(1)) if rstb.startswith('BIT') else None
    plls.append(dict(id=apmixed_ids.add(vid), name=cname.strip('"'), reg=num(reg),
                     en_reg=num(en_reg), en_mask=num(en_mask), en_bit=num(en_bit),
                     pwr_reg=num(pwr_reg), flags=flags.replace(' ', ''),
                     rstb=rstb_v, pd_reg=num(pd_reg), pd_shift=num(pd_shift),
                     tuner_reg=num(tuner_reg), tuner_en_reg=num(tuner_en_reg),
                     tuner_en_bit=num(tuner_en_bit), pcw_reg=num(pcw_reg),
                     pcw_shift=num(pcw_shift), pcwbits=num(pcwbits)))

# --------------------------------------------------------------- gates ----


def gate_regs(src):
    regs = {}
    for m in re.finditer(r'static const struct mtk_gate_regs (\w+)_cg_regs = \{(.*?)\};', src, re.S):
        vals = dict(re.findall(r'\.(\w+)\s*=\s*(0x[0-9a-fA-F]+|\d+)', m.group(2)))
        regs[m.group(1)] = {k: int(v, 0) for k, v in vals.items()}
    return regs


def gate_ops(src):
    ops = {}
    for m in re.finditer(r'#define GATE_(\w+)\(.*?\.regs = &(\w+)_cg_regs.*?\.ops = &(\w+),', src, re.S):
        ops[m.group(1)] = (m.group(2), m.group(3))
    return ops


def gates(src, table, ids):
    regs, ops = gate_regs(src), gate_ops(src)
    out = []
    for name, a in calls(block(src, table)):
        bank = name[len('GATE_'):]
        cname = a[1].strip('"')
        if DROP_NAME.search(cname):
            continue
        regname, op = ops[bank]
        parent = a[2].strip('"')
        if PARENT_RENAME.match(parent):
            parent = 'i2c_ck'
        out.append(dict(bank=bank, regs=regname, op=op, id=ids.add(a[0]), name=cname,
                        parent=parent, shift=int(a[3]), crit=cname in CRITICAL))
    return out, regs


ifrao_gates, ifrao_regs = gates(bus_src, 'static const struct mtk_gate ifrao_clks[]', ifrao_ids)
perao_gates, perao_regs = gates(peri_src, 'static const struct mtk_gate perao_clks[]', perao_ids)
imp_gates = [(suffix, *gates(peri_src, f'static const struct mtk_gate {v}_clks[]', ids))
             for suffix, v, ids in IMP]

# ------------------------------------------------------------- emitters ----

HDR = '''// SPDX-License-Identifier: GPL-2.0-only
/*
 * Copyright (c) 2022 MediaTek Inc.
 * Author: Chuan-Wen Chen <chuan-wen.chen@mediatek.com>
 * Copyright (c) 2026 Haipeng Lin <jimmie.lin@gmail.com>
 *
 * MediaTek MT6835 {what} clock controller.
 *
 * Register layout and clock tree from MediaTek's MT6835 vendor driver.
 */
'''

INCLUDES = '''#include <dt-bindings/clock/mediatek,mt6835-clock.h>

#include <linux/clk-provider.h>
#include <linux/module.h>
#include <linux/of_device.h>
#include <linux/platform_device.h>

'''


def driver_tail(prefix, desc, compat, drvname, what, probe='mtk_clk_simple_probe',
                remove='mtk_clk_simple_remove'):
    return f'''
static const struct of_device_id of_match_clk_mt6835_{prefix}[] = {{
	{{ .compatible = "{compat}", .data = &{desc} }},
	{{ /* sentinel */ }}
}};
MODULE_DEVICE_TABLE(of, of_match_clk_mt6835_{prefix});

static struct platform_driver clk_mt6835_{prefix}_drv = {{
	.probe = {probe},
	.remove = {remove},
	.driver = {{
		.name = "{drvname}",
		.of_match_table = of_match_clk_mt6835_{prefix},
	}},
}};
module_platform_driver(clk_mt6835_{prefix}_drv);

MODULE_DESCRIPTION("MediaTek MT6835 {what} clock controller driver");
MODULE_LICENSE("GPL");
'''


def emit_parents(muxes):
    seen, out = set(), []
    for e in muxes:
        p = e['parents']
        if p in seen:
            continue
        seen.add(p)
        out.append(f'static const char * const {p}[] = {{\n')
        for n in PARENTS[p]:
            out.append(f'\t"{n}",\n')
        out.append('};\n\n')
    return ''.join(out)


# Glitch-free muxes that only switch while both the old and the new parent
# run (MediaTek's GPU driver re-parents mfg_pll_sel only with it enabled).
# Their parent is chosen once (assigned-clock-parents), not by rate.
PARENT_ENABLE_MUXES = {'mfg_pll_sel'}


def emit_mux(e):
    flags = 'CLK_SET_RATE_PARENT' + (' | CLK_IS_CRITICAL' if e['crit'] else '')
    if e['name'] in PARENT_ENABLE_MUXES:
        flags += ' | CLK_OPS_PARENT_ENABLE | CLK_SET_RATE_NO_REPARENT'
    n, p, i = f'"{e["name"]}"', e['parents'], e['id']
    if e['macro'] == 'MUX_GATE_CLR_SET_UPD':
        return (f'\tMUX_GATE_CLR_SET_UPD_FLAGS({i}, {n}, {p},\n'
                f'\t\t{hexs(e["ofs"])}, {hexs(e["set"])}, {hexs(e["clr"])}, '
                f'{e["shift"]}, {e["width"]}, {e["gate"]},\n'
                f'\t\t{hexs(e["upd_ofs"])}, {e["upd"]}, {flags}),\n')
    if e['macro'] == 'MUX_CLR_SET_UPD':
        return (f'\tMUX_CLR_SET_UPD_FLAGS({i}, {n}, {p},\n'
                f'\t\t{hexs(e["ofs"])}, {hexs(e["set"])}, {hexs(e["clr"])}, '
                f'{e["shift"]}, {e["width"]},\n'
                f'\t\t{hexs(e["upd_ofs"])}, {e["upd"]}, {flags}),\n')
    return (f'\tMUX_CLR_SET_UPD_FLAGS({i}, {n}, {p},\n'
            f'\t\t{hexs(e["ofs"])}, {hexs(e["set"])}, {hexs(e["clr"])}, '
            f'{e["shift"]}, {e["width"]},\n'
            f'\t\t0, -1, {flags}),\n')


def write(path, text):
    full = os.path.join(linux, path)
    with open(full, 'w') as f:
        f.write(text)
    print('wrote', path)


MUX_FLAGS_MACRO = '''/* A mux without a gate bit, with clock flags. */
#define MUX_CLR_SET_UPD_FLAGS(_id, _name, _parents, _mux_ofs,		\\
			      _mux_set_ofs, _mux_clr_ofs, _shift, _width,	\\
			      _upd_ofs, _upd, _flags)			\\
	GATE_CLR_SET_UPD_FLAGS(_id, _name, _parents, _mux_ofs,		\\
			       _mux_set_ofs, _mux_clr_ofs, _shift, _width,	\\
			       0, _upd_ofs, _upd, _flags,		\\
			       mtk_mux_clr_set_upd_ops)

'''

# topckgen
t = [HDR.format(what='topckgen'), INCLUDES,
     '#include "clk-mtk.h"\n#include "clk-mux.h"\n\n', MUX_FLAGS_MACRO,
     'static DEFINE_SPINLOCK(mt6835_topckgen_lock);\n\n',
     'static const struct mtk_fixed_factor top_divs[] = {\n']
for i, n, p, m, d in factors:
    t.append(f'\tFACTOR({i}, "{n}", "{p}", {m}, {d}),\n')
t.append('};\n\n')
t.append(emit_parents(top_muxes))
comp_parents = sorted({c[3] for c in composites if c[0] == 'MUX'}, key=list(PARENTS).index)
for p in comp_parents:
    t.append(f'static const char * const {p}[] = {{\n')
    t += [f'\t"{n}",\n' for n in PARENTS[p]]
    t.append('};\n\n')
t.append('static const struct mtk_mux top_muxes[] = {\n')
t += [emit_mux(e) for e in top_muxes]
t.append('};\n\n')
t.append('static const struct mtk_composite top_composites[] = {\n')
for c in composites:
    if c[0] == 'MUX':
        _, i, n, p, ofs, shift, width = c
        t.append(f'\tMUX({i}, "{n}", {p}, {hexs(ofs)}, {shift}, {width}),\n')
    else:
        _, i, n, p, gofs, gbit, dofs, dwidth, dshift = c
        t.append(f'\tDIV_GATE({i}, "{n}", "{p}", {hexs(gofs)}, {gbit},\n'
                 f'\t\t {hexs(dofs)}, {dwidth}, {dshift}),\n')
t.append('};\n')
t.append('''
/*
 * The GPU runs from mfgpll through mfg_pll_sel. While mfgpll relocks to a
 * new rate, park the mux on the GPU reference clock (parent 0), as
 * MediaTek's GPU driver does.
 */
static int clk_mt6835_reg_mfg_mux_notifier(struct device *dev, struct clk *clk)
{
	struct mtk_mux_nb *mfg_mux_nb;
	int i;

	mfg_mux_nb = devm_kzalloc(dev, sizeof(*mfg_mux_nb), GFP_KERNEL);
	if (!mfg_mux_nb)
		return -ENOMEM;

	for (i = 0; i < ARRAY_SIZE(top_muxes); i++)
		if (top_muxes[i].id == CLK_TOP_MFG_PLL_SEL)
			break;
	if (i == ARRAY_SIZE(top_muxes))
		return -EINVAL;

	mfg_mux_nb->ops = top_muxes[i].ops;
	mfg_mux_nb->bypass_index = 0;

	return devm_mtk_clk_mux_notifier_register(dev, clk, mfg_mux_nb);
}

static const struct mtk_clk_desc topck_desc = {
	.factor_clks = top_divs,
	.num_factor_clks = ARRAY_SIZE(top_divs),
	.mux_clks = top_muxes,
	.num_mux_clks = ARRAY_SIZE(top_muxes),
	.composite_clks = top_composites,
	.num_composite_clks = ARRAY_SIZE(top_composites),
	.clk_lock = &mt6835_topckgen_lock,
	.clk_notifier_func = clk_mt6835_reg_mfg_mux_notifier,
	.mfg_clk_idx = CLK_TOP_MFG_PLL_SEL,
};
''')
t.append(driver_tail('topckgen', 'topck_desc', 'mediatek,mt6835-topckgen',
                     'clk-mt6835-topckgen', 'topckgen'))
write('drivers/clk/mediatek/clk-mt6835-topckgen.c', ''.join(t))

# vlpckgen
t = [HDR.format(what='VLP (very low power) clock generator'), INCLUDES,
     '#include "clk-mtk.h"\n#include "clk-mux.h"\n\n', MUX_FLAGS_MACRO,
     'static DEFINE_SPINLOCK(mt6835_vlpckgen_lock);\n\n']
t.append(emit_parents(vlp_muxes))
t.append('static const struct mtk_mux vlp_muxes[] = {\n')
t += [emit_mux(e) for e in vlp_muxes]
t.append('};\n')
t.append('''
static const struct mtk_clk_desc vlpck_desc = {
	.mux_clks = vlp_muxes,
	.num_mux_clks = ARRAY_SIZE(vlp_muxes),
	.clk_lock = &mt6835_vlpckgen_lock,
};
''')
t.append(driver_tail('vlpckgen', 'vlpck_desc', 'mediatek,mt6835-vlpckgen',
                     'clk-mt6835-vlpckgen', 'VLP clock generator'))
write('drivers/clk/mediatek/clk-mt6835-vlpckgen.c', ''.join(t))

# apmixedsys
t = [HDR.format(what='apmixedsys (PLL)'), INCLUDES,
     '#include "clk-mtk.h"\n#include "clk-pll.h"\n\n',
     '#define MT6835_PLL_FMAX\t\t(3800UL * MHZ)\n',
     '#define MT6835_PLL_FMIN\t\t(1500UL * MHZ)\n',
     '#define MT6835_INTEGER_BITS\t8\n\n',
     '''#define PLL(_id, _name, _reg, _pwr_reg, _en_mask, _flags, _rst_bar_mask,	\\
	    _pd_reg, _pd_shift, _tuner_reg, _tuner_en_reg, _tuner_en_bit,	\\
	    _pcw_reg, _pcwbits) {						\\
		.id = _id,							\\
		.name = _name,							\\
		.reg = _reg,							\\
		.pwr_reg = _pwr_reg,						\\
		.en_mask = _en_mask,						\\
		.flags = _flags,						\\
		.rst_bar_mask = _rst_bar_mask,					\\
		.fmax = MT6835_PLL_FMAX,					\\
		.fmin = MT6835_PLL_FMIN,					\\
		.pd_reg = _pd_reg,						\\
		.pd_shift = _pd_shift,						\\
		.tuner_reg = _tuner_reg,					\\
		.tuner_en_reg = _tuner_en_reg,					\\
		.tuner_en_bit = _tuner_en_bit,					\\
		.pcw_reg = _pcw_reg,						\\
		.pcwbits = _pcwbits,						\\
		.pcwibits = MT6835_INTEGER_BITS,				\\
	}

/* A PLL whose post-divider follows a frequency table. */
#define PLL_DIV(_id, _name, _reg, _pwr_reg, _en_mask, _flags,		\\
		_rst_bar_mask, _pd_reg, _pd_shift, _tuner_reg,		\\
		_tuner_en_reg, _tuner_en_bit, _pcw_reg, _pcwbits,	\\
		_div_table) {						\\
		.id = _id,							\\
		.name = _name,							\\
		.reg = _reg,							\\
		.pwr_reg = _pwr_reg,						\\
		.en_mask = _en_mask,						\\
		.flags = _flags,						\\
		.rst_bar_mask = _rst_bar_mask,					\\
		.fmax = MT6835_PLL_FMAX,					\\
		.fmin = MT6835_PLL_FMIN,					\\
		.pd_reg = _pd_reg,						\\
		.pd_shift = _pd_shift,						\\
		.tuner_reg = _tuner_reg,					\\
		.tuner_en_reg = _tuner_en_reg,					\\
		.tuner_en_bit = _tuner_en_bit,					\\
		.pcw_reg = _pcw_reg,						\\
		.pcwbits = _pcwbits,						\\
		.pcwibits = MT6835_INTEGER_BITS,				\\
		.div_table = _div_table,					\\
	}

/*
 * mfgpll (GPU) post-dividers by output frequency, as MediaTek's GPU driver
 * chooses them: the VCO stays well above its minimum, e.g. 790 MHz runs
 * from a 3160 MHz VCO divided by 4 rather than 1580 MHz divided by 2.
 */
static const struct mtk_pll_div_table mfgpll_div_table[] = {
	{ .div = 0, .freq = MT6835_PLL_FMAX },
	{ .div = 1, .freq = 1900000000 },
	{ .div = 2, .freq = 950000000 },
	{ .div = 3, .freq = 475000000 },
	{ .div = 4, .freq = 237500000 },
	{ } /* sentinel */
};

''',
     '/*\n * armpll_ll, armpll_bl, ccipll, mainpll and mpll feed the CPUs, the\n'
     ' * interconnect and DRAM: always on (PLL_AO).\n */\n',
     'static const struct mtk_pll_data plls[] = {\n']
for p in plls:
    # Every PLL is enabled through bit 0 of its CON0 (the base register).
    assert p['en_reg'] == p['reg'] and p['en_bit'] == 0, p
    assert p['pcw_shift'] == 0, p
    flags = p['flags'].replace('|', ' | ') or '0'
    rstb = f'BIT({p["rstb"]})' if 'HAVE_RST_BAR' in flags else '0'
    if p['name'] == 'mfgpll':
        t.append(f'\tPLL_DIV({p["id"]}, "{p["name"]}", {hexs(p["reg"])}, {hexs(p["pwr_reg"])}, '
                 f'{hexs(p["en_mask"]) if p["en_mask"] else 0},\n'
                 f'\t\t{flags}, {rstb}, {hexs(p["pd_reg"])}, {p["pd_shift"]},\n'
                 f'\t\t{hexs(p["tuner_reg"]) if p["tuner_reg"] else 0}, '
                 f'{hexs(p["tuner_en_reg"]) if p["tuner_en_reg"] else 0}, {p["tuner_en_bit"]}, '
                 f'{hexs(p["pcw_reg"])}, {p["pcwbits"]}, mfgpll_div_table),\n')
        continue
    t.append(f'\tPLL({p["id"]}, "{p["name"]}", {hexs(p["reg"])}, {hexs(p["pwr_reg"])}, '
             f'{hexs(p["en_mask"]) if p["en_mask"] else 0},\n'
             f'\t    {flags}, {rstb}, {hexs(p["pd_reg"])}, {p["pd_shift"]},\n'
             f'\t    {hexs(p["tuner_reg"]) if p["tuner_reg"] else 0}, '
             f'{hexs(p["tuner_en_reg"]) if p["tuner_en_reg"] else 0}, {p["tuner_en_bit"]}, '
             f'{hexs(p["pcw_reg"])}, {p["pcwbits"]}),\n')
t.append('};\n')
t.append('''
static int clk_mt6835_apmixed_probe(struct platform_device *pdev)
{
	struct device_node *node = pdev->dev.of_node;
	struct clk_hw_onecell_data *clk_data;
	int r;

	clk_data = mtk_alloc_clk_data(ARRAY_SIZE(plls));
	if (!clk_data)
		return -ENOMEM;

	r = mtk_clk_register_plls(&pdev->dev, plls, ARRAY_SIZE(plls), clk_data);
	if (r)
		goto free_apmixed_data;

	r = of_clk_add_hw_provider(node, of_clk_hw_onecell_get, clk_data);
	if (r)
		goto unregister_plls;

	platform_set_drvdata(pdev, clk_data);

	return 0;

unregister_plls:
	mtk_clk_unregister_plls(plls, ARRAY_SIZE(plls), clk_data);
free_apmixed_data:
	mtk_free_clk_data(clk_data);
	return r;
}

static void clk_mt6835_apmixed_remove(struct platform_device *pdev)
{
	struct device_node *node = pdev->dev.of_node;
	struct clk_hw_onecell_data *clk_data = platform_get_drvdata(pdev);

	of_clk_del_provider(node);
	mtk_clk_unregister_plls(plls, ARRAY_SIZE(plls), clk_data);
	mtk_free_clk_data(clk_data);
}

static const struct of_device_id of_match_clk_mt6835_apmixed[] = {
	{ .compatible = "mediatek,mt6835-apmixedsys" },
	{ /* sentinel */ }
};
MODULE_DEVICE_TABLE(of, of_match_clk_mt6835_apmixed);

static struct platform_driver clk_mt6835_apmixed_drv = {
	.probe = clk_mt6835_apmixed_probe,
	.remove = clk_mt6835_apmixed_remove,
	.driver = {
		.name = "clk-mt6835-apmixed",
		.of_match_table = of_match_clk_mt6835_apmixed,
	},
};
module_platform_driver(clk_mt6835_apmixed_drv);

MODULE_DESCRIPTION("MediaTek MT6835 apmixedsys clock controller driver");
MODULE_LICENSE("GPL");
''')
write('drivers/clk/mediatek/clk-mt6835-apmixedsys.c', ''.join(t))


def emit_gate_driver(fname, what, prefix, glist, regs, table, desc, compat, drv):
    t = [HDR.format(what=what), INCLUDES, '#include "clk-gate.h"\n#include "clk-mtk.h"\n\n']
    used = []
    for g in glist:
        if g['regs'] not in used:
            used.append(g['regs'])
    for r in used:
        v = regs[r]
        t.append(f'static const struct mtk_gate_regs {r}_cg_regs = {{\n'
                 f'\t.set_ofs = {hexs(v["set_ofs"])},\n\t.clr_ofs = {hexs(v["clr_ofs"])},\n'
                 f'\t.sta_ofs = {hexs(v["sta_ofs"])},\n}};\n\n')
    banks = []
    for g in glist:
        if g['bank'] not in banks:
            banks.append(g['bank'])
    for b in banks:
        g = next(x for x in glist if x['bank'] == b)
        t.append(f'#define GATE_{b}(_id, _name, _parent, _shift)\t\t\t\\\n'
                 f'\tGATE_MTK(_id, _name, _parent, &{g["regs"]}_cg_regs, _shift,\t\\\n'
                 f'\t\t &{g["op"]})\n\n')
        if any(x['crit'] for x in glist if x['bank'] == b):
            t.append(f'#define GATE_{b}_CRIT(_id, _name, _parent, _shift)\t\t\\\n'
                     f'\tGATE_MTK_FLAGS(_id, _name, _parent, &{g["regs"]}_cg_regs,\t\\\n'
                     f'\t\t       _shift, &{g["op"]}, CLK_IS_CRITICAL)\n\n')
    t.append(f'static const struct mtk_gate {table}[] = {{\n')
    for g in glist:
        mac = f'GATE_{g["bank"]}' + ('_CRIT' if g['crit'] else '')
        t.append(f'\t{mac}({g["id"]}, "{g["name"]}", "{g["parent"]}", {g["shift"]}),\n')
    t.append('};\n')
    t.append(f'''
static const struct mtk_clk_desc {desc} = {{
	.clks = {table},
	.num_clks = ARRAY_SIZE({table}),
}};
''')
    t.append(driver_tail(prefix, desc, compat, drv, what))
    write(fname, ''.join(t))


emit_gate_driver('drivers/clk/mediatek/clk-mt6835-infra_ao.c', 'infracfg_ao', 'infra_ao',
                 ifrao_gates, ifrao_regs, 'infra_ao_clks', 'infra_ao_desc',
                 'mediatek,mt6835-infracfg-ao', 'clk-mt6835-infra-ao')
emit_gate_driver('drivers/clk/mediatek/clk-mt6835-peri_ao.c', 'pericfg_ao', 'peri_ao',
                 perao_gates, perao_regs, 'peri_ao_clks', 'peri_ao_desc',
                 'mediatek,mt6835-pericfg-ao', 'clk-mt6835-peri-ao')

# imp_iic_wrap (I2C bus clock gates, one block per group of buses)
t = [HDR.format(what='imp_iic_wrap (I2C bus clock gates)'), INCLUDES,
     '#include "clk-gate.h"\n#include "clk-mtk.h"\n\n']
for suffix, gl, regs in imp_gates:
    r = gl[0]['regs']
    v = regs[r]
    t.append(f'static const struct mtk_gate_regs imp_iic_wrap_{suffix}_cg_regs = {{\n'
             f'\t.set_ofs = {hexs(v["set_ofs"])},\n\t.clr_ofs = {hexs(v["clr_ofs"])},\n'
             f'\t.sta_ofs = {hexs(v["sta_ofs"])},\n}};\n\n')
    t.append(f'#define GATE_IMP_IIC_WRAP_{suffix.upper()}(_id, _name, _parent, _shift)\t\\\n'
             f'\tGATE_MTK(_id, _name, _parent, &imp_iic_wrap_{suffix}_cg_regs, _shift,\t\\\n'
             f'\t\t &{gl[0]["op"]})\n\n')
    t.append(f'static const struct mtk_gate imp_iic_wrap_{suffix}_clks[] = {{\n')
    for g in gl:
        t.append(f'\tGATE_IMP_IIC_WRAP_{suffix.upper()}({g["id"]}, "{g["name"]}", "{g["parent"]}", {g["shift"]}),\n')
    t.append('};\n\n')
    t.append(f'static const struct mtk_clk_desc imp_iic_wrap_{suffix}_desc = {{\n'
             f'\t.clks = imp_iic_wrap_{suffix}_clks,\n'
             f'\t.num_clks = ARRAY_SIZE(imp_iic_wrap_{suffix}_clks),\n}};\n\n')
t.append('static const struct of_device_id of_match_clk_mt6835_imp_iic_wrap[] = {\n')
for suffix, gl, regs in imp_gates:
    t.append(f'\t{{ .compatible = "mediatek,mt6835-imp-iic-wrap-{suffix}", .data = &imp_iic_wrap_{suffix}_desc }},\n')
t.append('''	{ /* sentinel */ }
};
MODULE_DEVICE_TABLE(of, of_match_clk_mt6835_imp_iic_wrap);

static struct platform_driver clk_mt6835_imp_iic_wrap_drv = {
	.probe = mtk_clk_simple_probe,
	.remove = mtk_clk_simple_remove,
	.driver = {
		.name = "clk-mt6835-imp_iic_wrap",
		.of_match_table = of_match_clk_mt6835_imp_iic_wrap,
	},
};
module_platform_driver(clk_mt6835_imp_iic_wrap_drv);

MODULE_DESCRIPTION("MediaTek MT6835 imp_iic_wrap clock controllers driver");
MODULE_LICENSE("GPL");
''')
write('drivers/clk/mediatek/clk-mt6835-imp_iic_wrap.c', ''.join(t))

# dt-bindings header
h = ['/* SPDX-License-Identifier: (GPL-2.0-only OR BSD-2-Clause) */\n',
     '/*\n * Clock IDs for the MediaTek MT6835 clock controllers.\n */\n\n',
     '#ifndef _DT_BINDINGS_CLOCK_MEDIATEK_MT6835_H\n',
     '#define _DT_BINDINGS_CLOCK_MEDIATEK_MT6835_H\n']
for title, ids in (('APMIXEDSYS', apmixed_ids), ('TOPCKGEN', top_ids),
                   ('VLPCKGEN', vlp_ids), ('INFRACFG_AO', ifrao_ids),
                   ('PERICFG_AO', perao_ids), ('IMP_IIC_WRAP_C', IMP[0][2]),
                   ('IMP_IIC_WRAP_EN', IMP[1][2]), ('IMP_IIC_WRAP_S', IMP[2][2]),
                   ('IMP_IIC_WRAP_WS', IMP[3][2])):
    h.append(f'\n/* {title} */\n')
    for i, n in enumerate(ids.names):
        tabs = '\t' * max(1, (48 - len('#define ' + n) + 7) // 8)
        h.append(f'#define {n}{tabs}{i}\n')
h.append('\n#endif /* _DT_BINDINGS_CLOCK_MEDIATEK_MT6835_H */\n')
write('include/dt-bindings/clock/mediatek,mt6835-clock.h', ''.join(h))
