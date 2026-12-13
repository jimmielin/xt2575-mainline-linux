#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Decode the panel module's ext_params (struct mtk_panel_params) and
default_mode (struct drm_display_mode) using offsets compiled from the vendor header.

layout.o: compile the struct definitions of the vendor mtk_panel_ext.h for aarch64
with an initialised array of offsetof() values in the order of `names` below
(clang --target=aarch64-linux-gnu -ffreestanding -c layout.c).
The sycamore modules were built against a header with 8 more bytes before
dsc_params than the vegas26 source tree has; DSC_SHIFT corrects for that (check:
dsc_params.enable must read 1 and pic_width 1600)."""
DSC_SHIFT = 8
import struct, subprocess, re, sys
ko = sys.argv[1]
names = 'size pll_clk data_rate phy_timcon physical_width_um physical_height_um lane_swap_en is_cphy dsc_params output_mode lcm_degree max_bl_level panel_name ssc_enable lcm_color_mode dsc_size dsc_ext_pps vfp_low_power dyn dyn_fps lane_swap pn_swap lcm_index cust_esd_check'.split()
def section(path, name):
    h = subprocess.run(['llvm-readelf', '-S', path], capture_output=True, text=True).stdout
    m = re.search(r'\]\s+%s\s+PROGBITS\s+[0-9a-f]+\s+([0-9a-f]+)\s+([0-9a-f]+)' % re.escape(name), h)
    o, n = int(m.group(1), 16), int(m.group(2), 16); return open(path, 'rb').read()[o:o + n]
L = section('layout.o', '.data'); off = dict(zip(names, struct.unpack_from('<%dI' % len(names), L)))
D = section(ko, '.data')
syms = {l.split()[2]: int(l.split()[0], 16) for l in subprocess.run(['llvm-nm', ko], capture_output=True, text=True).stdout.splitlines() if len(l.split()) == 3}
ep = syms['ext_params']
u = lambda o: struct.unpack_from('<I', D, ep + o)[0]
print('sizeof(mtk_panel_params) =', off['size'])
for k in ('pll_clk', 'data_rate', 'physical_width_um', 'physical_height_um', 'lane_swap_en', 'is_cphy', 'output_mode', 'lcm_degree', 'max_bl_level', 'ssc_enable', 'lcm_color_mode', 'vfp_low_power', 'lcm_index', 'cust_esd_check'):
    print('%-20s %d' % (k, u(off[k])))
print('phy_timcon', [u(off['phy_timcon'] + 4 * i) for i in range(15)])
pn = D[ep + off['panel_name']: ep + off['panel_name'] + 128].split(b'\0')[0]; print('panel_name', pn)
dscf = 'enable bdg_dsc_enable ver slice_mode rgb_swap dsc_cfg rct_on bit_per_channel dsc_line_buf_depth bp_enable bit_per_pixel pic_height pic_width slice_height slice_width chunk_size xmit_delay dec_delay scale_value increment_interval decrement_interval line_bpg_offset nfl_bpg_offset slice_bpg_offset initial_offset final_offset flatness_minqp flatness_maxqp rc_model_size rc_edge_factor rc_quant_incr_limit0 rc_quant_incr_limit1 rc_tgt_offset_hi rc_tgt_offset_lo'.split()
print('dsc_params:')
for i, k in enumerate(dscf):
    v = u(off['dsc_params'] + DSC_SHIFT + 4 * i); print('  %-22s %d (%#x)' % (k, v, v))
print('  ext_pps_cfg raw', D[ep + off['dsc_params'] + DSC_SHIFT + off['dsc_ext_pps']: ep + off['dsc_params'] + DSC_SHIFT + off['dsc_size']].hex())
dm = syms['default_mode']
# struct drm_display_mode (5.15): head(16) name[32] status(4) type(4) clock hdisplay hsync_start hsync_end htotal hskew vdisplay vsync_start vsync_end vtotal vscan flags ...
v = struct.unpack_from('<16I', D, dm)
print('default_mode raw u32[0..16]', v)
for k in ('rc_buf_thresh', 'range_min_qp', 'range_max_qp', 'range_bpg_ofs'):
    print(k, syms.get(k))
