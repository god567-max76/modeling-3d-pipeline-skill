#!/usr/bin/env python3
"""Zero-Token Parametric Asset Generator Library for bob 1.1.1 (.pipe).

Generates clean, BOM-free UTF-8 .pipe scripts for 8 high-frequency everyday archetypes
in ~15-40 ms so the LLM never wastes turns writing boilerplate geometry from scratch.

Usage:
  gen_asset.py list
  gen_asset.py <archetype> [--out path.pipe] [--eval] [--json] [archetype flags...]
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time


def _write_pipe(path: str, text: str) -> str:
    ap = os.path.abspath(path)
    os.makedirs(os.path.dirname(ap), exist_ok=True)
    with open(ap, "w", encoding="utf-8", newline="\n") as f:
        f.write(text.strip() + "\n")
    return ap


def gen_sword(style="han_jian", length=1.0, with_tassel=True, with_stand=True) -> str:
    s = float(length) / 1.0
    if style == "han_jian":
        blade_def = f"""# 8-faceted Han Jian blade
def oct_prof(hw, hf, ht) = [(hw,0.0),(hf,ht),(-hf,ht),(-hw,0.0),(-hf,-ht),(hf,-ht)]
_b0 = ({0.286*s:.4f}, oct_prof({0.0200*s:.5f},{0.0072*s:.5f},{0.0062*s:.5f}))
_b1 = ({0.520*s:.4f}, oct_prof({0.0185*s:.5f},{0.0066*s:.5f},{0.0056*s:.5f}))
_b2 = ({0.760*s:.4f}, oct_prof({0.0165*s:.5f},{0.0058*s:.5f},{0.0049*s:.5f}))
_b3 = ({0.900*s:.4f}, oct_prof({0.0150*s:.5f},{0.0053*s:.5f},{0.0044*s:.5f}))
_b4 = ({0.960*s:.4f}, oct_prof({0.0076*s:.5f},{0.0027*s:.5f},{0.0024*s:.5f}))
_b5 = ({1.006*s:.4f}, oct_prof({0.0004*s:.5f},{0.00015*s:.5f},{0.0002*s:.5f}))
blade = loft([_b0,_b1,_b2,_b3,_b4,_b5], align=false) | mat("brushed_steel")
_g_pts = [(-0.046*{s:.4f},0.0),(-0.036*{s:.4f},0.012*{s:.4f}),(-0.018*{s:.4f},0.017*{s:.4f}),(0.0,0.020*{s:.4f}),
          (0.018*{s:.4f},0.017*{s:.4f}),(0.036*{s:.4f},0.012*{s:.4f}),(0.046*{s:.4f},0.0),
          (0.036*{s:.4f},-0.012*{s:.4f}),(0.018*{s:.4f},-0.017*{s:.4f}),(0.0,-0.020*{s:.4f}),
          (-0.018*{s:.4f},-0.017*{s:.4f}),(-0.036*{s:.4f},-0.012*{s:.4f})]
_g_lo = [(x*0.92,y*0.92) for x,y in _g_pts]
_g_hi = [(x*0.86,y*0.86) for x,y in _g_pts]
_gw = loft([({0.248*s:.4f},_g_lo),({0.264*s:.4f},_g_pts),({0.282*s:.4f},_g_hi)], align=false)
_gc = loft([({0.280*s:.4f},[({0.024*s:.4f},0.0),({0.012*s:.4f},{0.010*s:.4f}),(0.0,{0.012*s:.4f}),({-0.012*s:.4f},{0.010*s:.4f}),({-0.024*s:.4f},0.0),({-0.012*s:.4f},{-0.010*s:.4f}),(0.0,{-0.012*s:.4f}),({0.012*s:.4f},{-0.010*s:.4f})]),
            ({0.304*s:.4f},[({0.021*s:.4f},0.0),({0.010*s:.4f},{0.008*s:.4f}),(0.0,{0.010*s:.4f}),({-0.010*s:.4f},{0.008*s:.4f}),({-0.021*s:.4f},0.0),({-0.010*s:.4f},{-0.008*s:.4f}),(0.0,{-0.010*s:.4f}),({0.010*s:.4f},{-0.008*s:.4f})])], align=false)
guard = _gw | add(_gc) | mat("gold", metallic=0.88, roughness=0.28)"""
        wrap_color = "(0.56, 0.11, 0.10)"
    elif style == "dao":
        blade_def = f"""# Tang Hengdao single-edge blade
def dao_prof(w, t, x0) = [(x0+w,0.0),(x0+w*0.2,t),(x0-w*0.7,t*0.95),(x0-w*0.7,-t*0.95),(x0+w*0.2,-t)]
_b0 = ({0.286*s:.4f}, dao_prof({0.017*s:.5f},{0.0038*s:.5f},0.0))
_b1 = ({0.560*s:.4f}, dao_prof({0.016*s:.5f},{0.0034*s:.5f},0.0))
_b2 = ({0.820*s:.4f}, dao_prof({0.015*s:.5f},{0.0030*s:.5f},0.0))
_b3 = ({0.945*s:.4f}, dao_prof({0.013*s:.5f},{0.0024*s:.5f},{-0.001*s:.5f}))
_b4 = ({1.006*s:.4f}, dao_prof({0.0010*s:.5f},{0.0004*s:.5f},{-0.007*s:.5f}))
blade = loft([_b0,_b1,_b2,_b3,_b4], align=false) | mat("brushed_steel")
guard = box({0.056*s:.4f},{0.036*s:.4f},{0.010*s:.4f},z0={0.270*s:.4f}) | bevel(all,{0.002*s:.4f},segs=2) | add(box({0.034*s:.4f},{0.016*s:.4f},{0.024*s:.4f},z0={0.280*s:.4f})) | mat("brass")"""
        wrap_color = "(0.16, 0.17, 0.20)"
    else:  # longsword
        blade_def = f"""# Western double-edge longsword blade
def dia(hw, ht) = [(hw,0.0),(0.0,ht),(-hw,0.0),(0.0,-ht)]
_b0 = ({0.278*s:.4f}, dia({0.026*s:.5f},{0.0068*s:.5f}))
_b1 = ({0.620*s:.4f}, dia({0.022*s:.5f},{0.0056*s:.5f}))
_b2 = ({0.880*s:.4f}, dia({0.016*s:.5f},{0.0042*s:.5f}))
_b3 = ({1.006*s:.4f}, dia({0.0006*s:.5f},{0.0003*s:.5f}))
blade = loft([_b0,_b1,_b2,_b3], align=false) | mat("brushed_steel")
_cb = box({0.185*s:.4f},{0.020*s:.4f},{0.016*s:.4f},z0={0.264*s:.4f}) | bevel(all,{0.003*s:.4f},segs=2)
_cg = sphere({0.013*s:.4f}, at=[({-0.094*s:.4f},0,{0.272*s:.4f}),({0.094*s:.4f},0,{0.272*s:.4f})], segs=16)
guard = _cb | add(_cg) | mat("steel")"""
        wrap_color = "(0.28, 0.16, 0.10)"

    tassel_def = ""
    base_z = -0.014 * s
    if with_tassel:
        base_z = -0.138 * s
        tassel_def = f"""
tassel_ring = torus({0.009*s:.4f},{0.0020*s:.4f},segs=20,rings=8) | rot(90,0,0) | move(0,0,{0.010*s:.4f}) | mat("brass")
_cl = cyl({0.0020*s:.4f},{0.055*s:.4f},z0={-0.050*s:.4f},segs=10) | move({-0.003*s:.4f},0,0)
_cr = cyl({0.0020*s:.4f},{0.055*s:.4f},z0={-0.050*s:.4f},segs=10) | move({0.003*s:.4f},0,0)
_kn = sphere({0.0065*s:.4f},segs=16) | move(0,0,{-0.052*s:.4f})
_tf = cone({0.0115*s:.4f},{0.0045*s:.4f},{0.068*s:.4f},z0={-0.120*s:.4f},segs=16)
tassel = _cl | add(_cr) | add(_kn) | add(_tf) | mat("paint",color=(0.76,0.14,0.14),roughness=0.75)"""

    stand_def = ""
    if with_stand:
        stand_def = f"""
stand_base = box({0.20*s:.4f},{0.20*s:.4f},{0.014*s:.4f},z0={base_z:.4f}) | bevel(all,{0.003*s:.4f},segs=2) | mat("paint",color=(0.20,0.22,0.26),roughness=0.82)"""

    return f"""# Parametric sword ({style}), total length ~{length:.2f} m (generated by gen_asset.py)
_pom_base = cyl({0.024*s:.4f},{0.012*s:.4f},z0={0.020*s:.4f},segs=32) | bevel(bottom_rim,{0.002*s:.4f},segs=2)
_pom_neck = cyl({0.016*s:.4f},{0.016*s:.4f},z0={0.030*s:.4f},segs=32)
_pom_ring = torus({0.019*s:.4f},{0.0032*s:.4f},segs=32,rings=12) | move(0,0,{0.024*s:.4f})
_pom_cap = cyl({0.014*s:.4f},{0.008*s:.4f},z0={0.017*s:.4f},segs=24)
pommel = _pom_base | add(_pom_neck) | add(_pom_ring) | add(_pom_cap) | mat("brass")

_grip_prof = [({0.0185*s:.5f}*cos(i*2*pi/24),{0.0115*s:.5f}*sin(i*2*pi/24)) for i in range(24)]
grip_core = extrude2d(_grip_prof,z0={0.044*s:.4f},z1={0.252*s:.4f}) | mat("walnut")

_wr = torus({0.016*s:.4f},{0.0045*s:.4f},segs=24,rings=10) | scale(1.18,0.78,1.0)
_wzs = [{0.068*s:.4f}+i*{0.020*s:.4f} for i in range(1, 9)]
grip_wrap = _wr | move(0,0,{0.068*s:.4f})
 | add([_wr | move(0,0,z) for z in _wzs])
 | add(cyl({0.0195*s:.4f},{0.012*s:.4f},z0={0.046*s:.4f},segs=24) | scale(1.02,0.68,1.0))
 | add(cyl({0.0195*s:.4f},{0.012*s:.4f},z0={0.236*s:.4f},segs=24) | scale(1.02,0.68,1.0))
 | mat("paint",color={wrap_color},roughness=0.72)

{blade_def}
{tassel_def}
{stand_def}

light("area",at=({1.4*s:.3f},{-1.6*s:.3f},{1.8*s:.3f}),look=(0,0,{0.48*s:.3f}),power={140*s*s:.1f},size={1.0*s:.2f})
light("area",at=({-1.2*s:.3f},{1.4*s:.3f},{1.0*s:.3f}),look=(0,0,{0.48*s:.3f}),power={70*s*s:.1f},size={1.0*s:.2f})
camera(({0.28*s:.3f},{-1.76*s:.3f},{0.58*s:.3f}),(0,0,{0.44*s:.3f}),fov=44)
"""


def gen_stand(phone_w=74.0, phone_t=11.0, angle=68.0, wall=3.2) -> str:
    w = float(phone_w) + 6.0
    t = float(wall)
    t_slot = float(phone_t) + 1.5
    lip_h = 16.0
    base_d = 92.0
    back_h = 108.0
    cham_v = min(4.0, t * 1.1)
    cham_e = min(1.2, t * 0.35)
    return f"""# Parametric FDM support-free phone stand (units: mm, generated by gen_asset.py)
units("mm")
_ang = {float(angle):.2f}
_w = {w:.2f}
_t = {t:.2f}
_slot = {t_slot:.2f}
_base = box(_w, {base_d:.2f}, _t*2.5, z0=0) | bevel(vertical, {cham_v:.2f}, segs=2)
_lip_f = box(_w, _t*1.6, {lip_h:.2f}, z0=0) | bevel(top_rim, {cham_e:.2f}, segs=2) | move(0, {-base_d/2 + t*0.8:.2f}, 0)
_back = box(_w, _t*2.0, {back_h:.2f}, z0=0) | bevel(top_rim, {cham_e:.2f}, segs=2) | rot(90-_ang, 0, 0) | move(0, {-base_d/2 + t*1.6 + t_slot + t:.2f}, 0)
_gus_l = box(_t*1.6, {base_d*0.62:.2f}, {back_h*0.42:.2f}, z0=0) | bevel(top_rim, {cham_e:.2f}, segs=2) | move({-w/2 + t*0.8:.2f}, 12, 0)
_gus_r = box(_t*1.6, {base_d*0.62:.2f}, {back_h*0.42:.2f}, z0=0) | bevel(top_rim, {cham_e:.2f}, segs=2) | move({w/2 - t*0.8:.2f}, 12, 0)
_trim = box(_w+4, {base_d:.2f}, {back_h:.2f}, z0=0) | rot(90-_ang, 0, 0) | move(0, {-base_d/2 + t*1.6 + t_slot + t + 55:.2f}, 40)
_cable_slot = box(22, _t*6, {lip_h*2.2:.2f}, z0=0) | move(0, {-base_d/2 + t:.2f}, 4)
stand = _base | add(_lip_f) | add(_back) | add(_gus_l) | add(_gus_r) | cut(_trim) | cut(_cable_slot) | cut(box(_w+20, {base_d+80:.2f}, 40, z0=-40)) | mat("paint",color=(0.24,0.48,0.78),roughness=0.45)
camera((180, -210, 140), (0, 0, 42), fov=38)
"""


def gen_box_enclosure(w=100.0, d=70.0, h=40.0, wall=3.0, lid=True) -> str:
    lid_block = ""
    if lid:
        lid_z = h + max(10.0, wall * 3.0)
        lip_h = wall * 1.5
        lid_block = f"""
_lid_top = box({w:.2f}, {d:.2f}, {wall:.2f}, z0={lid_z:.2f}) | bevel(vertical, {wall*1.5:.2f}, segs=4) | bevel(top_rim, {wall*0.45:.2f}, segs=2)
_lid_lip = box({w-2*wall-0.6:.2f}, {d-2*wall-0.6:.2f}, {lip_h:.2f}, z0={lid_z-lip_h:.2f}) | bevel(vertical, {max(0.8,wall*0.5):.2f}, segs=3) | cut(box({w-4*wall:.2f}, {d-4*wall:.2f}, {lip_h+1.0:.2f}, z0={lid_z-lip_h-0.5:.2f}))
lid = _lid_top | add(_lid_lip) | mat("paint",color=(0.90,0.52,0.22),roughness=0.42)"""
    return f"""# Parametric box enclosure with optional lipped lid (units: mm, generated by gen_asset.py)
units("mm")
_outer = box({w:.2f}, {d:.2f}, {h:.2f}, z0=0) | bevel(vertical, {wall*1.5:.2f}, segs=4) | bevel(bottom_rim, {min(1.0,wall*0.3):.2f}, segs=2)
_cavity = box({w-2*wall:.2f}, {d-2*wall:.2f}, {h:.2f}, z0={wall:.2f}) | bevel(vertical, {max(1.0,wall*0.8):.2f}, segs=3)
base = _outer | cut(_cavity) | mat("paint",color=(0.24,0.50,0.72),roughness=0.45)
{lid_block}
camera(({w*2.2:.1f}, {-d*2.8:.1f}, {h*2.6:.1f}), (0, 0, {h*0.55:.1f}), fov=38)
"""


def gen_gear_demo(z1=16, z2=24, mod=0.008, h=0.015, frames=24) -> str:
    z1, z2, mod, h = int(z1), int(z2), float(mod), float(h)
    cd = mod * (z1 + z2) / 2.0
    r1 = mod * z1 / 2.0
    r2 = mod * z2 / 2.0
    ang_off = 180.0 / z2 if z2 % 2 == 0 else 0.0
    return f"""# Meshing animated spur gear demo (generated by gen_asset.py)
render(frames={int(frames)}, fps=12)
_deg = 360 * t / 2.0
_cd = {cd:.5f}
_r1 = {r1:.5f}
_r2 = {r2:.5f}
baseplate = box({cd + mod*(z1+z2)*0.75:.5f}, {max(r1,r2)*2.6:.5f}, {h*0.6:.5f}, z0=0) | bevel(all, {h*0.1:.5f}, segs=2) | move(_cd/2, 0, 0) | mat("concrete")
pin_1 = cyl({mod*1.1:.5f}, {h*2.1:.5f}, z0={h*0.4:.5f}, segs=24) | mat("chrome")
pin_2 = cyl({mod*1.1:.5f}, {h*2.1:.5f}, z0={h*0.4:.5f}, segs=24) | move(_cd, 0, 0) | mat("chrome")
gear_1 = gear({z1}, module={mod}, h={h}, bore={mod*1.2:.5f}) | rot(0, 0, _deg) | move(0, 0, {h*1.12:.5f}) | mat("paint",color=(0.88,0.34,0.18),roughness=0.38)
gear_2 = gear({z2}, module={mod}, h={h}, bore={mod*1.2:.5f}) | rot(0, 0, {ang_off:.3f} - _deg*{z1}/{z2}) | move(_cd, 0, {h*1.12:.5f}) | mat("paint",color=(0.20,0.52,0.84),roughness=0.38)
camera((_cd/2, {-cd*3.4:.4f}, {cd*2.5:.4f}), (_cd/2, 0, {h*0.9:.4f}), fov=40)
"""


def gen_crystal(ctype="nacl", a=0.28) -> str:
    a = float(a)
    h = a / 2.0
    if ctype == "bcc":
        return f"""# BCC crystal unit cell (generated by gen_asset.py)
_h = {h:.5f}
_corners = [(x*_h,y*_h,z*_h) for x in (-1,1) for y in (-1,1) for z in (-1,1)]
corners = sphere({a*0.12:.5f}, at=_corners) | mat("paint",color=(0.20,0.55,0.88),roughness=0.32)
center = sphere({a*0.13:.5f}) | mat("paint",color=(0.90,0.42,0.18),roughness=0.32)
_bx = box({a:.5f},0.006,0.006); _by = box(0.006,{a:.5f},0.006); _bz = box(0.006,0.006,{a:.5f})
frame = _bx | move(0,-_h,-_h) | add(_bx,at=[(0,_h,-_h),(0,-_h,_h),(0,_h,_h)])
 | add(_by,at=[(-_h,0,-_h),(_h,0,-_h),(-_h,0,_h),(_h,0,_h)])
 | add(_bz,at=[(-_h,-_h,0),(_h,-_h,0),(-_h,_h,0),(_h,_h,0)]) | mat("aluminum")
camera(({a*2.25:.3f},{-a*2.55:.3f},{a*1.85:.3f}),(0,0,0),fov=40)
"""
    if ctype == "fcc":
        return f"""# FCC crystal unit cell (generated by gen_asset.py)
_h = {h:.5f}
_pts = [(x*_h,y*_h,z*_h) for x in (-1,0,1) for y in (-1,0,1) for z in (-1,0,1) if (abs(x)+abs(y)+abs(z)) in (1,3)]
atoms = sphere({a*0.105:.5f}, at=_pts) | mat("paint",color=(0.22,0.62,0.88),roughness=0.32)
_bx = box({a:.5f},0.006,0.006); _by = box(0.006,{a:.5f},0.006); _bz = box(0.006,0.006,{a:.5f})
frame = _bx | move(0,-_h,-_h) | add(_bx,at=[(0,_h,-_h),(0,-_h,_h),(0,_h,_h)])
 | add(_by,at=[(-_h,0,-_h),(_h,0,-_h),(-_h,0,_h),(_h,0,_h)])
 | add(_bz,at=[(-_h,-_h,0),(_h,-_h,0),(-_h,_h,0),(_h,_h,0)]) | mat("aluminum")
camera(({a*2.25:.3f},{-a*2.55:.3f},{a*1.85:.3f}),(0,0,0),fov=40)
"""
    # Default: NaCl
    return f"""# NaCl FCC ionic crystal unit cell (generated by gen_asset.py)
_h = {h:.5f}
_cl = [(x*_h,y*_h,z*_h) for x in (-1,0,1) for y in (-1,0,1) for z in (-1,0,1) if (x+y+z+3)%2==0]
_na = [(x*_h,y*_h,z*_h) for x in (-1,0,1) for y in (-1,0,1) for z in (-1,0,1) if (x+y+z+3)%2==1]
cl_ions = sphere({a*0.128:.5f}, at=_cl) | mat("paint",color=(0.18,0.78,0.28),roughness=0.35)
na_ions = sphere({a*0.078:.5f}, at=_na) | mat("paint",color=(0.55,0.30,0.88),roughness=0.35)
_bx = box({a:.5f},0.007,0.007); _by = box(0.007,{a:.5f},0.007); _bz = box(0.007,0.007,{a:.5f})
bonds = _bx | move(0,-_h,-_h) | add(_bx,at=[(0,0,-_h),(0,_h,-_h),(0,-_h,0),(0,0,0),(0,_h,0),(0,-_h,_h),(0,0,_h),(0,_h,_h)])
 | add(_by,at=[(-_h,0,-_h),(0,0,-_h),(_h,0,-_h),(-_h,0,0),(0,0,0),(_h,0,0),(-_h,0,_h),(0,0,_h),(_h,0,_h)])
 | add(_bz,at=[(-_h,-_h,0),(0,-_h,0),(_h,-_h,0),(-_h,0,0),(0,0,0),(_h,0,0),(-_h,_h,0),(0,_h,0),(_h,_h,0)]) | mat("aluminum")
camera(({a*2.25:.3f},{-a*2.55:.3f},{a*1.85:.3f}),(0,0,0),fov=40)
"""


def gen_floorplan(w=8.0, d=6.0, h=1.8, wall=0.2) -> str:
    w, d, h, t = float(w), float(d), float(h), float(wall)
    return f"""# Parametric 2B1L cutaway whitebox floorplan (generated by gen_asset.py)
_w = {w:.2f}; _d = {d:.2f}; _h = {h:.2f}; _t = {t:.2f}
floor_slab = box(_w, _d, 0.08, z0=-0.08) | mat("paint",color=(0.86,0.86,0.84),roughness=0.82)
_wn = box(_w, _t, _h, z0=0) | move(0, _d/2-_t/2, 0)
_ws = box(_w, _t, _h, z0=0) | move(0, -_d/2+_t/2, 0) | cut(box(1.1, _t*2, _h*0.85, z0=0) | move(-0.6, -_d/2+_t/2, 0))
_ww = box(_t, _d, _h, z0=0) | move(-_w/2+_t/2, 0, 0)
_we = box(_t, _d, _h, z0=0) | move(_w/2-_t/2, 0, 0)
_wi1 = box(_t, _d*0.58, _h, z0=0) | move(-_w*0.10, _d*0.21, 0)
_wi2 = box(_w*0.42, _t, _h, z0=0) | move(_w*0.29, 0.0, 0) | cut(box(0.9, _t*2, _h*0.85, z0=0) | move(_w*0.18, 0.0, 0))
walls = _wn | add(_ws) | add(_ww) | add(_we) | add(_wi1) | add(_wi2) | mat("paint",color=(0.95,0.95,0.94),roughness=0.86)
bed_master = box(1.8, 2.0, 0.50, z0=0) | move(_w*0.28, _d*0.28, 0) | mat("paint",color=(0.80,0.84,0.89),roughness=0.78)
bed_guest = box(1.5, 1.9, 0.48, z0=0) | move(_w*0.28, -_d*0.25, 0) | mat("paint",color=(0.83,0.85,0.82),roughness=0.78)
sofa = box(2.4, 0.9, 0.72, z0=0) | move(-_w*0.28, _d*0.12, 0) | mat("paint",color=(0.76,0.78,0.82),roughness=0.82)
table = box(1.2, 0.7, 0.42, z0=0) | move(-_w*0.28, -_d*0.12, 0) | mat("paint",color=(0.88,0.82,0.74),roughness=0.75)
camera(({w*1.22:.2f}, {-d*1.48:.2f}, {h*5.6:.2f}), (0, 0, 0.4), fov=42)
"""


def gen_room_fit(room_w=3.0, room_d=2.5, desk_w=1.2, desk_d=0.6, chair_depth=0.55) -> str:
    rw, rd, dw, dd, cd = float(room_w), float(room_d), float(desk_w), float(desk_d), float(chair_depth)
    return f"""# Parametric room spatial-fit whitebox (generated by gen_asset.py)
_rw = {rw:.2f}; _rd = {rd:.2f}; _h = 1.65; _t = 0.14
floor = box(_rw, _rd, 0.05, z0=-0.05) | mat("paint",color=(0.88,0.88,0.86),roughness=0.85)
wall_back = box(_rw, _t, _h, z0=0) | move(0, _rd/2-_t/2, 0) | mat("paint",color=(0.95,0.95,0.94),roughness=0.88)
wall_left = box(_t, _rd, _h, z0=0) | move(-_rw/2+_t/2, 0, 0) | mat("paint",color=(0.95,0.95,0.94),roughness=0.88)
desk = box({dw:.2f}, {dd:.2f}, 0.75, z0=0) | move(-_rw/2+_t+{dw/2:.2f}+0.10, _rd/2-_t-{dd/2:.2f}-0.04, 0) | mat("paint",color=(0.35,0.58,0.84),roughness=0.62)
chair_zone = box({min(0.60, dw*0.55):.2f}, {cd:.2f}, 0.025, z0=0) | move(-_rw/2+_t+{dw/2:.2f}+0.10, _rd/2-_t-{dd:.2f}-{cd/2:.2f}-0.08, 0) | mat("paint",color=(0.95,0.72,0.34),roughness=0.70)
door_arc = cyl(0.82, 0.02, z0=0, segs=32) | cut(box(2.0, 2.0, 0.1, z0=-0.04) | move(-1.0, 0, 0)) | cut(box(2.0, 2.0, 0.1, z0=-0.04) | move(0, -1.0, 0)) | move(_rw/2-0.88, -_rd/2+0.08, 0) | mat("paint",color=(0.70,0.88,0.72),roughness=0.75)
camera(({rw*1.25:.2f}, {-rd*1.65:.2f}, {max(rw,rd)*1.50:.2f}), (0, 0, 0.35), fov=42)
"""


def gen_exploded_stack(explode=0.0, r=0.035) -> str:
    r = float(r)
    return f"""# Parametric axial exploded assembly (generated by gen_asset.py)
explode = {float(explode):.4f}
base = cyl({r:.4f}, {r*0.4:.4f}, z0=0) | mat("steel")
spacer = pipe({r*0.72:.4f}, {r*0.38:.4f}, {r*0.70:.4f}, z0={r*0.4:.4f}) | move(0, 0, explode*0.5) | mat("brass")
cap = pipe({r*1.05:.4f}, {r*0.38:.4f}, {r*0.32:.4f}, z0={r*1.10:.4f}) | move(0, 0, explode*1.0) | mat("paint",color=(0.18,0.48,0.82),roughness=0.40)
pin = cyl({r*0.32:.4f}, {r*1.65:.4f}, z0={r*0.06:.4f}) | move(0, 0, explode*1.45) | mat("chrome")
camera(({r*4.5:.3f}, {-r*5.1:.3f}, {r*3.5:.3f}+explode*0.6), (0, 0, {r*0.8:.3f}+explode*0.55), fov=38)
"""


ARCHETYPES = {
    "sword": {"fn": gen_sword, "desc": "Han Jian / Dao / Longsword reference (~1.0 m)", "flags": "--style han_jian|dao|longsword --length 1.0 --no-tassel --no-stand"},
    "stand": {"fn": gen_stand, "desc": "FDM support-free phone stand (mm)", "flags": "--phone-w 74 --phone-t 11 --angle 68 --wall 3.2"},
    "box_enclosure": {"fn": gen_box_enclosure, "desc": "Hollow electronics box with lipped lid (mm)", "flags": "--w 100 --d 70 --h 40 --wall 3 --no-lid"},
    "gear_demo": {"fn": gen_gear_demo, "desc": "Animated meshing spur gear pair on baseplate", "flags": "--z1 16 --z2 24 --mod 0.008 --h 0.015 --frames 24"},
    "crystal": {"fn": gen_crystal, "desc": "NaCl / BCC / FCC unit cell ball-and-stick", "flags": "--type nacl|bcc|fcc --a 0.28"},
    "floorplan": {"fn": gen_floorplan, "desc": "Cutaway 2B1L architectural whitebox floorplan (m)", "flags": "--w 8.0 --d 6.0 --h 1.8 --wall 0.2"},
    "room_fit": {"fn": gen_room_fit, "desc": "Room + desk + chair pull-out + door arc spatial check (m)", "flags": "--room-w 3.0 --room-d 2.5 --desk-w 1.2 --desk-d 0.6"},
    "exploded_stack": {"fn": gen_exploded_stack, "desc": "Parametric axial exploded assembly (--variant explode=...)", "flags": "--explode 0.0 --r 0.035"},
}


def main() -> int:
    t0 = time.perf_counter()
    if len(sys.argv) < 2 or sys.argv[1] in ("list", "-l", "--list"):
        print(json.dumps({k: {"desc": v["desc"], "flags": v["flags"]} for k, v in ARCHETYPES.items()}, ensure_ascii=False, indent=2))
        return 0

    p = argparse.ArgumentParser(description="Zero-Token Parametric bob (.pipe) Asset Generator")
    sub = p.add_subparsers(dest="arch", required=True)

    def add_common(sp):
        sp.add_argument("--out", required=True, help="Output .pipe file path")
        sp.add_argument("--eval", action="store_true", help="Immediately verify via bob eval --json --visibility")

    sp_sw = sub.add_parser("sword")
    sp_sw.add_argument("--style", choices=["han_jian", "dao", "longsword"], default="han_jian")
    sp_sw.add_argument("--length", type=float, default=1.0)
    sp_sw.add_argument("--no-tassel", action="store_true")
    sp_sw.add_argument("--no-stand", action="store_true")
    add_common(sp_sw)

    sp_st = sub.add_parser("stand")
    sp_st.add_argument("--phone-w", type=float, default=74.0)
    sp_st.add_argument("--phone-t", type=float, default=11.0)
    sp_st.add_argument("--angle", type=float, default=68.0)
    sp_st.add_argument("--wall", type=float, default=3.2)
    add_common(sp_st)

    sp_bx = sub.add_parser("box_enclosure")
    sp_bx.add_argument("--w", type=float, default=100.0)
    sp_bx.add_argument("--d", type=float, default=70.0)
    sp_bx.add_argument("--h", type=float, default=40.0)
    sp_bx.add_argument("--wall", type=float, default=3.0)
    sp_bx.add_argument("--no-lid", action="store_true")
    add_common(sp_bx)

    sp_gr = sub.add_parser("gear_demo")
    sp_gr.add_argument("--z1", type=int, default=16)
    sp_gr.add_argument("--z2", type=int, default=24)
    sp_gr.add_argument("--mod", type=float, default=0.008)
    sp_gr.add_argument("--h", type=float, default=0.015)
    sp_gr.add_argument("--frames", type=int, default=24)
    add_common(sp_gr)

    sp_cr = sub.add_parser("crystal")
    sp_cr.add_argument("--type", dest="ctype", choices=["nacl", "bcc", "fcc"], default="nacl")
    sp_cr.add_argument("--a", type=float, default=0.28)
    add_common(sp_cr)

    sp_fp = sub.add_parser("floorplan")
    sp_fp.add_argument("--w", type=float, default=8.0)
    sp_fp.add_argument("--d", type=float, default=6.0)
    sp_fp.add_argument("--h", type=float, default=1.8)
    sp_fp.add_argument("--wall", type=float, default=0.2)
    add_common(sp_fp)

    sp_rm = sub.add_parser("room_fit")
    sp_rm.add_argument("--room-w", type=float, default=3.0)
    sp_rm.add_argument("--room-d", type=float, default=2.5)
    sp_rm.add_argument("--desk-w", type=float, default=1.2)
    sp_rm.add_argument("--desk-d", type=float, default=0.6)
    sp_rm.add_argument("--chair-depth", type=float, default=0.55)
    add_common(sp_rm)

    sp_ex = sub.add_parser("exploded_stack")
    sp_ex.add_argument("--explode", type=float, default=0.0)
    sp_ex.add_argument("--r", type=float, default=0.035)
    add_common(sp_ex)

    a = p.parse_args()
    if a.arch == "sword":
        code = gen_sword(a.style, a.length, not a.no_tassel, not a.no_stand)
    elif a.arch == "stand":
        code = gen_stand(a.phone_w, a.phone_t, a.angle, a.wall)
    elif a.arch == "box_enclosure":
        code = gen_box_enclosure(a.w, a.d, a.h, a.wall, not a.no_lid)
    elif a.arch == "gear_demo":
        code = gen_gear_demo(a.z1, a.z2, a.mod, a.h, a.frames)
    elif a.arch == "crystal":
        code = gen_crystal(a.ctype, a.a)
    elif a.arch == "floorplan":
        code = gen_floorplan(a.w, a.d, a.h, a.wall)
    elif a.arch == "room_fit":
        code = gen_room_fit(a.room_w, a.room_d, a.desk_w, a.desk_d, a.chair_depth)
    elif a.arch == "exploded_stack":
        code = gen_exploded_stack(a.explode, a.r)
    else:
        return 1

    out_path = _write_pipe(a.out, code)
    res = {
        "archetype": a.arch,
        "out": out_path,
        "bytes": os.path.getsize(out_path),
        "gen_ms": round((time.perf_counter() - t0) * 1000.0, 2),
    }
    if a.eval:
        try:
            _sd = os.path.dirname(os.path.abspath(__file__))
            if _sd not in sys.path:
                sys.path.insert(0, _sd)
            import env_paths as _ep
            bob = _ep.find_bob()
        except Exception:
            bob = shutil.which("bob.cmd") or shutil.which("bob")
        if not bob:
            res["eval_ok"] = False
            res["eval_error"] = "bob_cli_not_found"
            print(json.dumps(res, ensure_ascii=False))
            return 1
        proc = subprocess.run([bob, "eval", "--json", "--visibility", out_path], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        line = [l for l in (proc.stdout or "").splitlines() if l.strip().startswith("{")][-1]
        ed = json.loads(line)
        res["eval_ok"] = bool(ed.get("ok"))
        res["bob_ms"] = ed.get("elapsed_ms")
        res["parts"] = len(ed.get("parts", {}))
        res["warnings"] = ed.get("warnings", [])
        if not res["eval_ok"]:
            res["eval_error"] = ed.get("error")
            print(json.dumps(res, ensure_ascii=False))
            return 1
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
