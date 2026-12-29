# -*- coding: utf-8 -*-
"""Reusable Blender Cycles GPU render kit:
- Auto GPU selection across OPTIX / CUDA / HIP / METAL / ONEAPI (prefers discrete GPU, CPU fallback)
- Safe compositor disable + AgX Punchy + OIDN RGB_ALBEDO_NORMAL
- Exact 8-corner bbox frustum-projection auto-framing camera
- Size-scaled lighting presets: studio_cyclorama | daylight_interior | moonlit_chiaroscuro
- Viewport Material Preview fixer

CLI usage:
  blender --background --factory-startup --python blender_hip_render_kit.py -- \
    --blend in.blend --out hero.png --preset studio_cyclorama --res 960x720 --samples 64
"""
import argparse
import json
import math
import os
import sys
import tempfile
import urllib.request
import bpy
import bmesh
from mathutils import Vector, Matrix


def hex_lin(h):
    h = h.lstrip("#")
    vals = [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    return tuple((c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4) for c in vals) + (1.0,)


def enable_gpu(scene, preferred_substr=""):
    """Select best Cycles GPU backend (OPTIX -> CUDA -> HIP -> METAL -> ONEAPI -> CPU)."""
    import re as _re
    scene.render.engine = "CYCLES"
    cp = bpy.context.preferences.addons["cycles"].preferences
    igpu_tokens = ("radeon graphics", "uhd graphics", "iris", "microsoft basic", "llvmpipe")
    for backend in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
        try:
            cp.compute_device_type = backend
            cp.get_devices()
            devs = [d for d in cp.devices if d.type == backend]
            if not devs:
                continue
            matched = [d for d in devs if preferred_substr and preferred_substr.lower() in d.name.lower()]
            if not matched:
                def _is_igpu(name: str) -> bool:
                    norm = _re.sub(r"\((?:tm|r)\)", "", name.lower())
                    norm = _re.sub(r"\s+", " ", norm)
                    return any(tok in norm for tok in igpu_tokens)
                discrete = [d for d in devs if not _is_igpu(d.name)]
                matched = discrete or devs
            for d in cp.devices:
                d.use = (d in matched)
            scene.cycles.device = "GPU"
            return [f"{backend}:{d.name}" for d in matched]
        except Exception:
            continue
    print("GPU_FALLBACK_CPU: no compatible Cycles GPU backend found")
    scene.cycles.device = "CPU"
    return ["CPU"]


def enable_hip_gpu(scene, preferred_substr=""):
    """Backward-compatible alias for enable_gpu()."""
    return enable_gpu(scene, preferred_substr=preferred_substr)


def setup_agx_oidn(scene, samples=48, adaptive_threshold=0.025, exposure=0.0, look="AgX - Punchy"):
    scene.render.use_compositing = False
    if hasattr(scene, "compositing_node_group"):
        scene.compositing_node_group = None
    scene.cycles.samples = int(samples)
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = float(adaptive_threshold)
    # Fast, firefly-free Cycles ray depth budget (vs default 12 bounces + caustics)
    scene.cycles.max_bounces = 6
    scene.cycles.diffuse_bounces = 3
    scene.cycles.glossy_bounces = 3
    scene.cycles.transmission_bounces = 6
    scene.cycles.transparent_max_bounces = 6
    scene.cycles.volume_bounces = 0
    if hasattr(scene.cycles, "caustics_reflective"):
        scene.cycles.caustics_reflective = False
    if hasattr(scene.cycles, "caustics_refractive"):
        scene.cycles.caustics_refractive = False
    if hasattr(scene.cycles, "sample_clamp_indirect"):
        scene.cycles.sample_clamp_indirect = 10.0
    if hasattr(scene.cycles, "use_light_tree"):
        scene.cycles.use_light_tree = True
    scene.cycles.use_denoising = True
    try:
        scene.cycles.denoiser = "OPENIMAGEDENOISE"
        scene.cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    except TypeError:
        pass
    try:
        scene.view_settings.view_transform = "AgX"
        scene.view_settings.look = str(look or "AgX - Punchy")
    except TypeError:
        pass
    scene.view_settings.exposure = float(exposure)


ART_DIRECTIONS = {
    "apple_minimal": {
        "preset": "studio_light",
        "bg_hex": "#e8ecf2",
        "bg_strength": 0.62,
        "floor_hex": "#e7ebf1",
        "floor_roughness": 0.58,
        "key_hex": "#fff7ec", "key_e": 190, "key_spread": 72,
        "rim_hex": "#d4e5ff", "rim_e": 165, "rim_spread": 60,
        "fill_hex": "#eef3fb", "fill_e": 24, "fill_spread": 112,
        "top_hex": "#ffffff", "top_e": 58, "top_spread": 92,
        "look": "AgX - Medium High Contrast",
        "exposure_bias": -0.02,
        "lens": 85.0, "elevation": 11.0, "azimuth": 30.0, "margin": 1.48,
        "realism": "lived_in",
    },
    "luxury_dark": {
        "preset": "studio_cyclorama",
        "bg_hex": "#0b0e15",
        "bg_strength": 0.48,
        "floor_hex": "#07090d",
        "floor_roughness": 0.98,
        "key_hex": "#ffe4bf", "key_e": 185, "key_spread": 68,
        "rim_hex": "#cfe0ff", "rim_e": 175, "rim_spread": 58,
        "fill_hex": "#a8b8d0", "fill_e": 36, "fill_spread": 108,
        "top_hex": "#f7ecda", "top_e": 42, "top_spread": 80,
        "look": "AgX - Punchy",
        "exposure_bias": 0.14,
        "lens": 90.0, "elevation": 12.0, "azimuth": 34.0, "margin": 1.42,
        "realism": "lived_in",
    },
    "muji_warm": {
        "preset": "daylight_interior",
        "bg_hex": "#e4d9c8",
        "bg_strength": 0.62,
        "floor_hex": "#e2d7c6",
        "floor_roughness": 0.72,
        "key_hex": "#ffd9a8", "key_e": 215, "key_spread": 58,
        "rim_hex": "#f5ead8", "rim_e": 90, "rim_spread": 88,
        "fill_hex": "#bcd2ef", "fill_e": 28, "fill_spread": 115,
        "top_hex": "#fff4e4", "top_e": 36, "top_spread": 105,
        "look": "AgX - Medium High Contrast",
        "exposure_bias": -0.02,
        "lens": 65.0, "elevation": 14.0, "azimuth": 28.0, "margin": 1.40,
        "realism": "lived_in",
    },
    "editorial_diagram": {
        "preset": "studio_light",
        "bg_hex": "#eef1f5",
        "bg_strength": 0.78,
        "floor_hex": "#e6eaf0",
        "floor_roughness": 0.74,
        "key_hex": "#fffbf5", "key_e": 125, "key_spread": 96,
        "rim_hex": "#e0eaf8", "rim_e": 95, "rim_spread": 92,
        "fill_hex": "#e4ecf7", "fill_e": 68, "fill_spread": 118,
        "top_hex": "#ffffff", "top_e": 78, "top_spread": 112,
        "look": "AgX - Base Contrast",
        "exposure_bias": 0.12,
        "lens": 75.0, "elevation": 25.0, "azimuth": 35.0, "margin": 1.42,
        "realism": "clean",
    },
    "cyber_editorial": {
        "preset": "studio_cyclorama",
        "bg_hex": "#0c1322",
        "bg_strength": 0.44,
        "floor_hex": "#121b2c",
        "floor_roughness": 0.36,
        "key_hex": "#7dd3fc", "key_e": 195, "key_spread": 66,
        "rim_hex": "#fbbf24", "rim_e": 270, "rim_spread": 56,
        "fill_hex": "#6fa4d8", "fill_e": 72, "fill_spread": 112,
        "top_hex": "#cfe6ff", "top_e": 88, "top_spread": 88,
        "look": "AgX - Punchy",
        "exposure_bias": 0.38,
        "lens": 50.0, "elevation": 10.0, "azimuth": 38.0, "margin": 1.36,
        "realism": "weathered",
    },
    "museum_gallery": {
        "preset": "moonlit_chiaroscuro",
        "bg_hex": "#121418",
        "bg_strength": 0.24,
        "floor_hex": "#1c1f25",
        "floor_roughness": 0.68,
        "key_hex": "#ffebd2", "key_e": 195, "key_spread": 46,
        "rim_hex": "#b8cce8", "rim_e": 110, "rim_spread": 58,
        "fill_hex": "#8c9bb3", "fill_e": 22, "fill_spread": 108,
        "top_hex": "#fff2df", "top_e": 62, "top_spread": 52,
        "look": "AgX - Punchy",
        "exposure_bias": 0.02,
        "lens": 85.0, "elevation": 12.0, "azimuth": 26.0, "margin": 1.45,
        "realism": "weathered",
    },
}


def _reset_kit_lights_and_world(scene, bg_hex, bg_strength):
    old_col = bpy.data.collections.get("Kit_Lights")
    if old_col:
        for o in list(old_col.objects):
            bpy.data.objects.remove(o, do_unlink=True)
    else:
        old_col = bpy.data.collections.new("Kit_Lights")
        scene.collection.children.link(old_col)

    world = scene.world or bpy.data.worlds.new("Kit_World")
    scene.world = world
    if getattr(world, "node_tree", None) is None:
        world.use_nodes = True
    wnt = world.node_tree
    wnt.nodes.clear()
    bg = wnt.nodes.new("ShaderNodeBackground")
    w_out = wnt.nodes.new("ShaderNodeOutputWorld")
    wnt.links.new(bg.outputs["Background"], w_out.inputs["Surface"])
    base_lin = hex_lin(bg_hex)
    # Soft vertical gradient dome (prevents pitch-black horizon band behind lit floor)
    tc = wnt.nodes.new("ShaderNodeTexCoord")
    sep = wnt.nodes.new("ShaderNodeSeparateXYZ")
    mr = wnt.nodes.new("ShaderNodeMapRange")
    mr.clamp = True
    mr.inputs[1].default_value = -0.15
    mr.inputs[2].default_value = 0.65
    mx = wnt.nodes.new("ShaderNodeMix")
    mx.data_type = "RGBA"
    mx.blend_type = "MIX"
    mx.inputs[6].default_value = (min(1.0, base_lin[0] * 1.45 + 0.008), min(1.0, base_lin[1] * 1.45 + 0.010), min(1.0, base_lin[2] * 1.50 + 0.014), 1.0)
    mx.inputs[7].default_value = (base_lin[0] * 0.68, base_lin[1] * 0.72, base_lin[2] * 0.80, 1.0)
    wnt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])
    wnt.links.new(sep.outputs["Z"], mr.inputs["Value"])
    wnt.links.new(mr.outputs["Result"], mx.inputs[0])
    wnt.links.new(mx.outputs[2], bg.inputs["Color"])
    bg.inputs["Strength"].default_value = float(bg_strength)
    return old_col, wnt, bg


def _bind_hdri_and_floor(scene, light_col, wnt, bg, center, mn, radius, *,
                         hdri_path=None, hdri_strength=0.65, hdri_rot_deg=0.0,
                         hdri_light_scale=0.55, add_backdrop=True, shadow_catcher=False,
                         floor_hex="#1c202a", floor_roughness=0.62, floor_spec=0.28,
                         floor_radius_mult=85.0):
    if hdri_path and os.path.exists(hdri_path):
        try:
            env = wnt.nodes.new("ShaderNodeTexEnvironment")
            env.image = bpy.data.images.load(hdri_path, check_existing=True)
            tc = wnt.nodes.new("ShaderNodeTexCoord")
            mp = wnt.nodes.new("ShaderNodeMapping")
            mp.inputs["Rotation"].default_value[2] = math.radians(float(hdri_rot_deg))
            wnt.links.new(tc.outputs["Generated"], mp.inputs["Vector"])
            wnt.links.new(mp.outputs["Vector"], env.inputs["Vector"])
            wnt.links.new(env.outputs["Color"], bg.inputs["Color"])
            bg.inputs["Strength"].default_value = float(hdri_strength)
            for lo in list(light_col.objects):
                if lo.type == "LIGHT":
                    lo.data.energy *= float(hdri_light_scale)
        except Exception as exc:
            print("HDRI_BIND_WARN:", exc)

    if add_backdrop and bpy.data.objects.get("Kit_Floor") is None:
        fl_r = radius * min(22.0, float(floor_radius_mult) * 0.28)
        bm = bmesh.new()
        bmesh.ops.create_cone(
            bm, cap_ends=True, segments=64,
            radius1=fl_r,
            radius2=fl_r,
            depth=max(0.002, radius * 0.02),
            matrix=Matrix.Translation((center.x, center.y, mn.z - max(0.001, radius * 0.01))),
        )
        me = bpy.data.meshes.new("Kit_Floor")
        bm.to_mesh(me); bm.free()
        fl = bpy.data.objects.new("Kit_Floor", me)
        fl["is_kit_backdrop"] = True
        fl.is_shadow_catcher = bool(shadow_catcher)
        light_col.objects.link(fl)
        m = bpy.data.materials.new("Kit_Floor_Mat")
        if getattr(m, "node_tree", None) is None:
            m.use_nodes = True
        nt = m.node_tree
        nt.nodes.clear()
        out_n = nt.nodes.new("ShaderNodeOutputMaterial")
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.inputs["Base Color"].default_value = hex_lin(floor_hex)
        bsdf.inputs["Roughness"].default_value = max(0.32, float(floor_roughness))
        if "Specular IOR Level" in bsdf.inputs:
            bsdf.inputs["Specular IOR Level"].default_value = max(0.0, min(0.12, float(floor_spec)))
        if shadow_catcher:
            nt.links.new(bsdf.outputs["BSDF"], out_n.inputs["Surface"])
        else:
            # Smooth Gaussian-like radial alpha falloff so floor melts invisibly into dome!
            tc = nt.nodes.new("ShaderNodeTexCoord")
            mp = nt.nodes.new("ShaderNodeMapping")
            mp.inputs["Location"].default_value = (-center.x / max(1e-4, fl_r * 0.48), -center.y / max(1e-4, fl_r * 0.48), 0.0)
            mp.inputs["Scale"].default_value = (1.0 / max(1e-4, fl_r * 0.48), 1.0 / max(1e-4, fl_r * 0.48), 0.0)
            grad = nt.nodes.new("ShaderNodeTexGradient")
            grad.gradient_type = "QUADRATIC_SPHERE"
            cr = nt.nodes.new("ShaderNodeValToRGB")
            cr.color_ramp.elements[0].position = 0.05
            cr.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
            cr.color_ramp.elements[1].position = 0.78
            cr.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
            trans = nt.nodes.new("ShaderNodeBsdfTransparent")
            mx_s = nt.nodes.new("ShaderNodeMixShader")
            nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
            nt.links.new(mp.outputs["Vector"], grad.inputs["Vector"])
            nt.links.new(grad.outputs["Fac"], cr.inputs["Fac"])
            nt.links.new(cr.outputs["Color"], mx_s.inputs["Fac"])
            nt.links.new(trans.outputs["BSDF"], mx_s.inputs[1])
            nt.links.new(bsdf.outputs["BSDF"], mx_s.inputs[2])
            nt.links.new(mx_s.outputs["Shader"], out_n.inputs["Surface"])
        m.diffuse_color = hex_lin(floor_hex)
        fl.data.materials.append(m)


def apply_art_direction(scene, target_objs, style_key, add_backdrop=True, shadow_catcher=False,
                        hdri_path=None, hdri_strength=0.65, hdri_rot_deg=0.0):
    """Apply curated flagship art-direction lighting/backdrop/AgX look. Returns dict of defaults."""
    key = str(style_key or "").strip().lower()
    if key not in ART_DIRECTIONS:
        raise ValueError(f"Unknown art_direction '{style_key}'. Valid: {sorted(ART_DIRECTIONS.keys())}")
    ad = ART_DIRECTIONS[key]
    mn, mx = compute_world_bbox(target_objs)
    center = (mn + mx) * 0.5
    radius = max(0.05, (mx - mn).length * 0.5)
    k_e = radius ** 2

    old_col, wnt, bg = _reset_kit_lights_and_world(scene, ad["bg_hex"], ad["bg_strength"])
    # Elongated flagship studio strip softboxes on specular styles for crisp ribbon highlights
    if key in ("apple_minimal", "luxury_dark", "cyber_editorial"):
        _add_area(scene, old_col, "Kit_Key", center + Vector((-2.4, -2.0, 1.9)) * radius, center, ad["key_hex"], ad["key_e"] * k_e, 0.85 * radius, 3.0 * radius, ad["key_spread"])
        _add_area(scene, old_col, "Kit_Rim", center + Vector((2.5, 1.9, 1.7)) * radius, center, ad["rim_hex"], ad["rim_e"] * k_e, 0.78 * radius, 3.4 * radius, ad["rim_spread"])
        _add_area(scene, old_col, "Kit_Fill", center + Vector((2.8, -2.2, 1.2)) * radius, center, ad["fill_hex"], ad["fill_e"] * k_e, 2.6 * radius, 2.2 * radius, ad["fill_spread"])
        _add_area(scene, old_col, "Kit_Top", center + Vector((-0.1, -0.1, 3.3)) * radius, center, ad["top_hex"], ad["top_e"] * k_e, 3.6 * radius, 0.90 * radius, ad["top_spread"])
    else:
        _add_area(scene, old_col, "Kit_Key", center + Vector((-2.5, -2.0, 2.0)) * radius, center, ad["key_hex"], ad["key_e"] * k_e, 1.3 * radius, 2.4 * radius, ad["key_spread"])
        _add_area(scene, old_col, "Kit_Rim", center + Vector((2.5, 1.9, 1.7)) * radius, center, ad["rim_hex"], ad["rim_e"] * k_e, 0.9 * radius, 2.8 * radius, ad["rim_spread"])
        _add_area(scene, old_col, "Kit_Fill", center + Vector((2.8, -2.2, 1.2)) * radius, center, ad["fill_hex"], ad["fill_e"] * k_e, 2.6 * radius, 2.2 * radius, ad["fill_spread"])
        _add_area(scene, old_col, "Kit_Top", center + Vector((-0.1, -0.1, 3.4)) * radius, center, ad["top_hex"], ad["top_e"] * k_e, 2.8 * radius, 1.6 * radius, ad["top_spread"])
    if key in ("luxury_dark", "cyber_editorial"):
        _add_area(scene, old_col, "Kit_BackRimL", center + Vector((-2.6, 2.2, 1.3)) * radius, center, ad["rim_hex"], ad["rim_e"] * 0.65 * k_e, 0.75 * radius, 2.4 * radius, 66)

    _bind_hdri_and_floor(
        scene, old_col, wnt, bg, center, mn, radius,
        hdri_path=hdri_path, hdri_strength=hdri_strength, hdri_rot_deg=hdri_rot_deg,
        hdri_light_scale=0.55, add_backdrop=add_backdrop, shadow_catcher=shadow_catcher,
        floor_hex=ad["floor_hex"], floor_roughness=ad["floor_roughness"], floor_spec=(0.0 if key in ("luxury_dark", "museum_gallery") else 0.06),
        floor_radius_mult=85.0,
    )

    t_exp = max(0.0, min(1.0, (radius - 0.08) / 0.27))
    t_smooth = t_exp * t_exp * (3.0 - 2.0 * t_exp)
    auto_exp = -0.82 + 0.44 * t_smooth + ad["exposure_bias"]
    return {
        "exposure": auto_exp,
        "look": ad["look"],
        "lens": ad["lens"],
        "elevation": ad["elevation"],
        "azimuth": ad["azimuth"],
        "margin": ad["margin"],
        "realism": ad["realism"],
    }


def compute_world_bbox(objs):
    mn = Vector((1e9, 1e9, 1e9))
    mx = Vector((-1e9, -1e9, -1e9))
    found = False
    for o in objs:
        if o.type != "MESH" or o.hide_render or o.data is None or len(o.data.vertices) == 0:
            continue
        found = True
        mw = o.matrix_world
        for corner in o.bound_box:
            wp = mw @ Vector(corner)
            mn.x, mn.y, mn.z = min(mn.x, wp.x), min(mn.y, wp.y), min(mn.z, wp.z)
            mx.x, mx.y, mx.z = max(mx.x, wp.x), max(mx.y, wp.y), max(mx.z, wp.z)
    if not found:
        return Vector((-0.5, -0.5, 0.0)), Vector((0.5, 0.5, 1.0))
    return mn, mx


def bbox_corners(mn, mx):
    return [Vector((x, y, z)) for x in (mn.x, mx.x) for y in (mn.y, mx.y) for z in (mn.z, mx.z)]


def auto_frame_camera(scene, objs, name="Kit_AutoCam", azimuth_deg=32.0, elevation_deg=20.0,
                      lens_mm=55.0, margin=1.24, fstop=5.6, res_x=960, res_y=720,
                      auto_macro_sharp=True):
    mn, mx = compute_world_bbox(objs)
    center = (mn + mx) * 0.5
    radius = max(0.01, (mx - mn).length * 0.5)
    az = math.radians(azimuth_deg)
    el = math.radians(elevation_deg)
    # Unit direction FROM target TOWARD camera (0 deg azimuth = -Y front!)
    cam_dir = Vector((
        math.sin(az) * math.cos(el),
        -math.cos(az) * math.cos(el),
        math.sin(el),
    )).normalized()
    world_up = Vector((0.0, 0.0, 1.0))
    right = world_up.cross(cam_dir)
    if right.length < 1e-5:
        right = Vector((1.0, 0.0, 0.0))
    right.normalize()
    up = cam_dir.cross(right).normalized()

    sensor_w = 36.0
    aspect = float(res_x) / max(1.0, float(res_y))
    tan_hx = (sensor_w * 0.5) / lens_mm
    tan_hy = tan_hx / aspect

    corners = bbox_corners(mn, mx)
    dist = 0.05
    for c in corners:
        rel = c - center
        depth = rel.dot(cam_dir)  # positive toward camera
        rx = abs(rel.dot(right))
        ry = abs(rel.dot(up))
        need_x = depth + (rx * margin) / tan_hx
        need_y = depth + (ry * margin) / tan_hy
        dist = max(dist, need_x, need_y)

    cam_loc = center + cam_dir * dist  # ALWAYS + cam_dir * dist!
    cd = bpy.data.cameras.get(name) or bpy.data.cameras.new(name)
    cd.lens = lens_mm
    cd.sensor_fit = "HORIZONTAL"
    cd.sensor_width = sensor_w
    cd.clip_start = max(0.001, dist * 0.02)
    cd.clip_end = max(50.0, dist * 30.0)
    use_dof = (fstop is not None and float(fstop) > 0.0)
    if use_dof and auto_macro_sharp and radius < 0.25 and abs(float(fstop) - 5.6) < 1e-6:
        use_dof = False
    cd.dof.use_dof = use_dof
    if cd.dof.use_dof:
        cd.dof.focus_distance = (center - cam_loc).length
        cd.dof.aperture_fstop = float(fstop)

    co = bpy.data.objects.get(name) or bpy.data.objects.new(name, cd)
    if co.name not in scene.collection.objects:
        scene.collection.objects.link(co)
    co.location = cam_loc
    co.rotation_euler = (center - cam_loc).to_track_quat("-Z", "Y").to_euler()
    scene.camera = co
    scene.render.resolution_x = int(res_x)
    scene.render.resolution_y = int(res_y)
    return co, center, dist


def _add_area(scene, col, name, pos, target, color_hex, energy, sx, sy, spread_deg=95):
    ld = bpy.data.lights.new(name, "AREA")
    ld.color = hex_lin(color_hex)[:3]
    ld.energy = energy
    ld.shape = "RECTANGLE"
    ld.size = sx
    ld.size_y = sy
    if hasattr(ld, "spread"):
        ld.spread = math.radians(spread_deg)
    lo = bpy.data.objects.new(name, ld)
    lo.location = Vector(pos)
    lo.rotation_euler = (Vector(target) - Vector(pos)).to_track_quat("-Z", "Y").to_euler()
    col.objects.link(lo)
    return lo


def ensure_polyhaven_hdri(hdri_id, resolution="1k", cache_dir=None, timeout=15.0):
    """Fetch & cache a CC0 Poly Haven HDRI (.hdr) directly with zero login. Returns path or None."""
    if not hdri_id:
        return None
    cdir = cache_dir or os.path.join(tempfile.gettempdir(), "modeling_hdri_cache")
    os.makedirs(cdir, exist_ok=True)
    safe_id = "".join(ch for ch in str(hdri_id) if ch.isalnum() or ch in ("_", "-"))
    out_hdr = os.path.join(cdir, f"{safe_id}_{resolution}.hdr")
    if os.path.exists(out_hdr) and os.path.getsize(out_hdr) > 10240:
        return out_hdr
    try:
        req = urllib.request.Request(
            f"https://api.polyhaven.com/files/{safe_id}",
            headers={"User-Agent": "modeling-3d-pipeline/5.2"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            meta = json.loads(resp.read().decode("utf-8", errors="replace"))
        hdri_info = ((meta.get("hdri") or {}).get(resolution) or {})
        fmt_info = hdri_info.get("hdr") or hdri_info.get("exr")
        if not fmt_info or "url" not in fmt_info:
            return None
        url = fmt_info["url"]
        ext = os.path.splitext(url.split("?")[0])[1] or ".hdr"
        out_path = os.path.join(cdir, f"{safe_id}_{resolution}{ext}")
        dl_req = urllib.request.Request(url, headers={"User-Agent": "modeling-3d-pipeline/5.2"})
        with urllib.request.urlopen(dl_req, timeout=timeout * 2.0) as dl:
            raw = dl.read()
        if len(raw) < 4096:
            return None
        with open(out_path, "wb") as f:
            f.write(raw)
        return out_path
    except Exception as exc:
        print("HDRI_FETCH_FALLBACK:", exc)
        return None


def load_pbr_texture_set(mat, tex_dir, tile_size_m=0.5, obj_scale=1.0):
    """Auto-bind Poly Haven / ambientCG CC0 PBR maps using physical box/UV scale."""
    if not tex_dir or not os.path.isdir(tex_dir) or getattr(mat, "node_tree", None) is None:
        return []
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        return []
    exts = (".png", ".jpg", ".jpeg", ".exr", ".tif", ".tiff")
    files = [fn for fn in os.listdir(tex_dir) if os.path.splitext(fn)[1].lower() in exts]
    if not files:
        return []

    def pick(keys):
        for fn in files:
            low = fn.lower()
            if any(k in low for k in keys):
                return os.path.join(tex_dir, fn)
        return None

    col_p = pick(("diff", "albedo", "basecolor", "base_color", "_col", "color"))
    rgh_p = pick(("rough", "_rgh"))
    met_p = pick(("metal", "_met"))
    nrm_p = pick(("nor_gl", "normalgl", "normal_gl", "normal", "_nor", "nrm"))
    ao_p = pick(("_ao", "ambientocclusion", "occlusion"))

    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    scale_val = max(0.05, float(obj_scale) / max(0.05, float(tile_size_m)))
    mp.inputs["Scale"].default_value = (scale_val, scale_val, scale_val)
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])

    bound = []

    def add_img(path, colorspace):
        im = bpy.data.images.load(path, check_existing=True)
        try:
            im.colorspace_settings.name = colorspace
        except Exception:
            pass
        nd = nt.nodes.new("ShaderNodeTexImage")
        nd.image = im
        nd.projection = "BOX"
        nd.projection_blend = 0.2
        nt.links.new(mp.outputs["Vector"], nd.inputs["Vector"])
        return nd

    col_node = None
    if col_p:
        col_node = add_img(col_p, "sRGB")
        bound.append("color")
    if ao_p and col_node is not None:
        ao_node = add_img(ao_p, "Non-Color")
        mx = nt.nodes.new("ShaderNodeMix")
        mx.data_type = "RGBA"
        mx.blend_type = "MULTIPLY"
        mx.inputs[0].default_value = 0.65
        nt.links.new(col_node.outputs["Color"], mx.inputs[6])
        nt.links.new(ao_node.outputs["Color"], mx.inputs[7])
        nt.links.new(mx.outputs[2], bsdf.inputs["Base Color"])
        bound.append("ao")
    elif col_node is not None:
        nt.links.new(col_node.outputs["Color"], bsdf.inputs["Base Color"])

    if rgh_p:
        rn = add_img(rgh_p, "Non-Color")
        nt.links.new(rn.outputs["Color"], bsdf.inputs["Roughness"])
        bound.append("roughness")
    if met_p:
        mn = add_img(met_p, "Non-Color")
        nt.links.new(mn.outputs["Color"], bsdf.inputs["Metallic"])
        bound.append("metallic")
    if nrm_p:
        nn = add_img(nrm_p, "Non-Color")
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nm.inputs["Strength"].default_value = 0.9
        nt.links.new(nn.outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
        bound.append("normal")
    return bound


def apply_realism_pass(mat, mode="clean", obj_radius=0.5):
    """Inject controlled real-world micro-imperfections onto a Principled BSDF material.

    Modes:
      clean      - no-op (zero overhead)
      lived_in   - subtle bevel edge highlight, AO crevice darkening, micro-roughness breakup
      weathered  - stronger crevice grime, Pointiness edge wear, wider roughness breakup
    """
    mkey = str(mode or "clean").strip().lower()
    if mkey in ("", "clean", "off", "none") or getattr(mat, "node_tree", None) is None:
        return False
    if mat.get("_realism_applied") == mkey:
        return False
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        return False
    # Skip glass & bright emitters so we never smudge optical/emissive surfaces
    if "Transmission Weight" in bsdf.inputs and bsdf.inputs["Transmission Weight"].default_value > 0.25:
        return False
    if "Emission Strength" in bsdf.inputs and bsdf.inputs["Emission Strength"].default_value > 0.2:
        return False

    is_weath = (mkey == "weathered")
    ao_fac = 0.42 if is_weath else 0.24
    wear_fac = 0.30 if is_weath else 0.10
    rgh_amp = 0.12 if is_weath else 0.06
    bevel_r = max(0.0006, min(0.012, float(obj_radius) * (0.008 if is_weath else 0.005)))
    ao_dist = max(0.02, min(0.5, float(obj_radius) * 0.22))

    # 1. AO crevice darkening (never overwrite texture albedo with chalky gray edge dust!)
    bc_in = bsdf.inputs["Base Color"]
    orig_bc_src = bc_in.links[0].from_socket if bc_in.is_linked else None
    has_img_tex = (orig_bc_src is not None and orig_bc_src.node.type == "TEX_IMAGE")
    is_metal = (not bsdf.inputs["Metallic"].is_linked) and (bsdf.inputs["Metallic"].default_value > 0.5)
    # Sample true representative color instead of hidden unlinked default gray
    rep_col = tuple(mat.diffuse_color) if (orig_bc_src is not None and tuple(bc_in.default_value[:3]) == (0.8, 0.8, 0.8)) else tuple(bc_in.default_value)
    if has_img_tex:
        ao_fac *= 0.65
        wear_fac = 0.0
    elif is_metal:
        wear_fac *= 0.45
    for lk in list(bc_in.links):
        nt.links.remove(lk)

    ao = nt.nodes.new("ShaderNodeAmbientOcclusion")
    ao.samples = 4
    ao.inputs["Distance"].default_value = ao_dist
    ao_mix = nt.nodes.new("ShaderNodeMix")
    ao_mix.data_type = "RGBA"
    ao_mix.blend_type = "MULTIPLY"
    ao_mix.inputs[0].default_value = ao_fac
    if orig_bc_src is not None:
        nt.links.new(orig_bc_src, ao_mix.inputs[6])
    else:
        ao_mix.inputs[6].default_value = rep_col
    nt.links.new(ao.outputs["Color"], ao_mix.inputs[7])
    cur_col_out = ao_mix.outputs[2]

    if wear_fac > 0.05:
        geom = nt.nodes.new("ShaderNodeNewGeometry")
        mr_p = nt.nodes.new("ShaderNodeMapRange")
        mr_p.clamp = True
        mr_p.inputs[1].default_value = 0.51
        mr_p.inputs[2].default_value = 0.60
        mr_p.inputs[3].default_value = 0.0
        mr_p.inputs[4].default_value = wear_fac
        nt.links.new(geom.outputs["Pointiness"], mr_p.inputs["Value"])
        wm = nt.nodes.new("ShaderNodeMix")
        wm.data_type = "RGBA"
        wm.blend_type = "MIX"
        nt.links.new(mr_p.outputs["Result"], wm.inputs[0])
        nt.links.new(cur_col_out, wm.inputs[6])
        wm.inputs[7].default_value = (
            min(1.0, rep_col[0] * 1.28 + 0.04),
            min(1.0, rep_col[1] * 1.25 + 0.03),
            min(1.0, rep_col[2] * 1.22 + 0.02),
            1.0,
        )
        cur_col_out = wm.outputs[2]

    nt.links.new(cur_col_out, bc_in)

    # 2. Micro-roughness breakup (skip when tiled PBR roughness map is already linked!)
    r_in = bsdf.inputs["Roughness"]
    orig_r_val = float(r_in.default_value)
    orig_r_src = r_in.links[0].from_socket if r_in.is_linked else None
    if not (orig_r_src is not None and orig_r_src.node.type == "TEX_IMAGE"):
        for lk in list(r_in.links):
            nt.links.remove(lk)
        tc = nt.nodes.new("ShaderNodeTexCoord")
        ns = nt.nodes.new("ShaderNodeTexNoise")
        ns.inputs["Scale"].default_value = 26.0 / max(0.15, float(obj_radius))
        ns.inputs["Detail"].default_value = 6.0 if is_weath else 4.0
        ns.inputs["Roughness"].default_value = 0.6
        nt.links.new(tc.outputs["Object"], ns.inputs["Vector"])
        rm = nt.nodes.new("ShaderNodeMapRange")
        rm.clamp = False
        rm.inputs[1].default_value = 0.25
        rm.inputs[2].default_value = 0.75
        rm.inputs[3].default_value = -rgh_amp
        rm.inputs[4].default_value = rgh_amp
        nt.links.new(ns.outputs["Fac"], rm.inputs["Value"])
        m_add = nt.nodes.new("ShaderNodeMath")
        m_add.operation = "ADD"
        m_add.use_clamp = True
        if orig_r_src is not None:
            nt.links.new(orig_r_src, m_add.inputs[0])
        else:
            m_add.inputs[0].default_value = orig_r_val
        nt.links.new(rm.outputs["Result"], m_add.inputs[1])
        nt.links.new(m_add.outputs["Value"], r_in)

    # 3. Cycles Bevel Shader for subtle micro-edge specular catches
    n_in = bsdf.inputs["Normal"]
    bev = nt.nodes.new("ShaderNodeBevel")
    bev.samples = 4
    bev.inputs["Radius"].default_value = bevel_r
    if n_in.is_linked:
        dst_node = n_in.links[0].from_node
        if dst_node.type == "BUMP" and "Normal" in dst_node.inputs and not dst_node.inputs["Normal"].is_linked:
            nt.links.new(bev.outputs["Normal"], dst_node.inputs["Normal"])
    else:
        nt.links.new(bev.outputs["Normal"], n_in)

    mat["_realism_applied"] = mkey
    return True


def apply_lighting_preset(scene, target_objs, preset="studio_cyclorama", add_backdrop=True,
                          shadow_catcher=False, hdri_path=None, hdri_strength=0.9, hdri_rot_deg=0.0):
    mn, mx = compute_world_bbox(target_objs)
    center = (mn + mx) * 0.5
    radius = max(0.05, (mx - mn).length * 0.5)
    k_e = radius ** 2

    old_col, wnt, bg = _reset_kit_lights_and_world(scene, "#0e1118", 0.32)
    t_exp = max(0.0, min(1.0, (radius - 0.08) / 0.27))
    t_smooth = t_exp * t_exp * (3.0 - 2.0 * t_exp)

    if preset == "studio_cyclorama":
        bg.inputs["Color"].default_value = hex_lin("#0e1118")
        bg.inputs["Strength"].default_value = 0.32
        _add_area(scene, old_col, "Kit_Key", center + Vector((-2.4, -2.1, 1.8)) * radius, center, "#fff0dc", 120 * k_e, 1.0 * radius, 2.6 * radius, 95)
        _add_area(scene, old_col, "Kit_Rim", center + Vector((2.5, 1.6, 1.6)) * radius, center, "#d8e6ff", 185 * k_e, 0.85 * radius, 3.0 * radius, 86)
        _add_area(scene, old_col, "Kit_Top", center + Vector((-0.2, -0.2, 3.4)) * radius, center, "#f4f6fa", 65 * k_e, 3.2 * radius, 1.0 * radius, 100)
        _add_area(scene, old_col, "Kit_Fill", center + Vector((2.8, -2.1, 1.1)) * radius, center, "#bfd4f4", 22 * k_e, 2.2 * radius, 2.0 * radius, 105)
        _add_area(scene, old_col, "Kit_BackBounce", center + Vector((-2.2, 2.4, 1.0)) * radius, center, "#b8c9e6", 34 * k_e, 2.0 * radius, 1.6 * radius, 95)
        exposure = -0.90 + 0.55 * t_smooth
    elif preset == "studio_light":
        bg.inputs["Color"].default_value = hex_lin("#dde3ec")
        bg.inputs["Strength"].default_value = 0.75
        _add_area(scene, old_col, "Kit_Key", center + Vector((-2.5, -2.0, 2.1)) * radius, center, "#fff6ea", 150 * k_e, 1.4 * radius, 2.4 * radius, 88)
        _add_area(scene, old_col, "Kit_Rim", center + Vector((2.4, 2.0, 1.8)) * radius, center, "#e8f1ff", 140 * k_e, 1.1 * radius, 2.6 * radius, 82)
        _add_area(scene, old_col, "Kit_Fill", center + Vector((2.8, -2.2, 1.2)) * radius, center, "#dbe7fa", 55 * k_e, 2.6 * radius, 2.2 * radius, 108)
        _add_area(scene, old_col, "Kit_Top", center + Vector((0.0, 0.0, 3.5)) * radius, center, "#ffffff", 85 * k_e, 3.2 * radius, 2.2 * radius, 105)
        exposure = -0.75 + 0.30 * t_smooth
    elif preset == "stylized_cel":
        bg.inputs["Color"].default_value = hex_lin("#1f2636")
        bg.inputs["Strength"].default_value = 0.48
        _add_area(scene, old_col, "Kit_Key", center + Vector((-2.2, -2.3, 2.0)) * radius, center, "#fff4e2", 175 * k_e, 1.0 * radius, 1.6 * radius, 58)
        _add_area(scene, old_col, "Kit_Rim", center + Vector((2.3, 2.0, 1.7)) * radius, center, "#9ed4ff", 210 * k_e, 0.9 * radius, 2.2 * radius, 52)
        _add_area(scene, old_col, "Kit_Fill", center + Vector((2.6, -2.0, 1.0)) * radius, center, "#b4c8ef", 48 * k_e, 2.4 * radius, 2.0 * radius, 115)
        _add_area(scene, old_col, "Kit_Top", center + Vector((0.0, 0.2, 3.2)) * radius, center, "#f2f6ff", 50 * k_e, 2.6 * radius, 1.4 * radius, 92)
        exposure = -0.55 + 0.30 * t_smooth
    elif preset == "daylight_interior":
        bg.inputs["Color"].default_value = hex_lin("#b8cce6")
        bg.inputs["Strength"].default_value = 0.55
        _add_area(scene, old_col, "Kit_SunWindow", center + Vector((-2.8, -1.6, 2.2)) * radius, center, "#ffe7c4", 190 * k_e, 1.8 * radius, 2.4 * radius, 55)
        _add_area(scene, old_col, "Kit_SkyBounce", center + Vector((2.4, -2.2, 1.4)) * radius, center, "#b9d3f5", 45 * k_e, 2.6 * radius, 2.2 * radius, 110)
        _add_area(scene, old_col, "Kit_RimSoft", center + Vector((1.6, 2.4, 1.8)) * radius, center, "#dce8ff", 55 * k_e, 1.8 * radius, 1.8 * radius, 95)
        exposure = -0.15
    elif preset == "moonlit_chiaroscuro":
        bg.inputs["Color"].default_value = hex_lin("#060b14")
        bg.inputs["Strength"].default_value = 0.45
        _add_area(scene, old_col, "Kit_LanternKey", center + Vector((-2.1, -2.5, 2.0)) * radius, center, "#ffdbb5", 160 * k_e, 1.2 * radius, 1.8 * radius, 68)
        _add_area(scene, old_col, "Kit_MoonRim", center + Vector((2.2, 2.1, 2.2)) * radius, center, "#a8cbff", 210 * k_e, 1.1 * radius, 2.2 * radius, 60)
        _add_area(scene, old_col, "Kit_BackSteel", center + Vector((-2.0, 2.0, 1.4)) * radius, center, "#8bb0ec", 110 * k_e, 1.0 * radius, 1.6 * radius, 64)
        _add_area(scene, old_col, "Kit_MistFill", center + Vector((2.0, -2.2, 0.8)) * radius, center, "#6f8ec2", 28 * k_e, 1.8 * radius, 1.8 * radius, 110)
        exposure = -0.35
    else:
        raise ValueError(f"Unknown preset: {preset}")

    floor_palette = {
        "studio_cyclorama": ("#1c202a", 0.62),
        "studio_light": ("#d8dee8", 0.58),
        "stylized_cel": ("#202634", 0.72),
    }
    col_hex, rgh = floor_palette.get(preset, ("#1a1e26", 0.68))
    _bind_hdri_and_floor(
        scene, old_col, wnt, bg, center, mn, radius,
        hdri_path=hdri_path, hdri_strength=hdri_strength, hdri_rot_deg=hdri_rot_deg,
        hdri_light_scale=0.45, add_backdrop=add_backdrop, shadow_catcher=shadow_catcher,
        floor_hex=col_hex, floor_roughness=rgh, floor_spec=0.35, floor_radius_mult=38.0,
    )
    return exposure


def set_viewport_material_preview():
    for scr in bpy.data.screens:
        for area in scr.areas:
            if area.type == "VIEW_3D":
                sh = area.spaces.active.shading
                sh.type = "MATERIAL"
                sh.color_type = "MATERIAL"
                sh.use_scene_lights = True
                sh.use_scene_world = False


def parse_cli():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--blend", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--preset", default="studio_cyclorama",
                   choices=["studio_cyclorama", "studio_light", "stylized_cel", "daylight_interior", "moonlit_chiaroscuro"])
    p.add_argument("--res", default="960x720")
    p.add_argument("--samples", type=int, default=64)
    p.add_argument("--azimuth", type=float, default=28.0)
    p.add_argument("--elevation", type=float, default=18.0)
    p.add_argument("--lens", type=float, default=55.0)
    p.add_argument("--margin", type=float, default=1.24)
    p.add_argument("--exposure", type=float, default=None)
    p.add_argument("--no-backdrop", action="store_true")
    p.add_argument("--shadow-catcher", action="store_true")
    p.add_argument("--transparent-bg", action="store_true")
    p.add_argument("--replace-lights", action="store_true")
    return p.parse_args(argv)


def is_backdrop_mesh(o, extra_names=None):
    if o is None or o.type != "MESH":
        return False
    if o.get("is_kit_backdrop"):
        return True
    nm = o.name.lower()
    if nm.startswith("kit_"):
        return True
    if extra_names:
        if isinstance(extra_names, str):
            extra_set = {extra_names.lower()}
        else:
            extra_set = {str(x).lower() for x in extra_names}
        if nm in extra_set:
            return True
    return False


def main():
    args = parse_cli()
    bpy.ops.wm.open_mainfile(filepath=args.blend)
    scene = bpy.context.scene
    gpus = enable_gpu(scene)
    target_objs = [o for o in bpy.data.objects if o.type == "MESH" and not is_backdrop_mesh(o)]
    if not target_objs:
        target_objs = [o for o in bpy.data.objects if o.type == "MESH"]

    if args.replace_lights:
        for o in list(bpy.data.objects):
            if o.type == "LIGHT":
                bpy.data.objects.remove(o, do_unlink=True)
        add_bd = (not args.no_backdrop) and (not args.transparent_bg or args.shadow_catcher)
        auto_exp = apply_lighting_preset(
            scene, target_objs, args.preset,
            add_backdrop=add_bd, shadow_catcher=args.shadow_catcher,
        )
    else:
        auto_exp = scene.view_settings.exposure if args.exposure is None else args.exposure

    if args.transparent_bg:
        scene.render.film_transparent = True
        scene.render.image_settings.color_mode = "RGBA"
        if not args.shadow_catcher:
            for o in bpy.data.objects:
                if is_backdrop_mesh(o):
                    o.hide_render = True

    rx, ry = [int(v) for v in args.res.lower().split("x")]
    setup_agx_oidn(scene, samples=args.samples, exposure=auto_exp if args.exposure is None else args.exposure)
    auto_frame_camera(scene, target_objs, azimuth_deg=args.azimuth, elevation_deg=args.elevation,
                      lens_mm=args.lens, margin=args.margin, res_x=rx, res_y=ry)

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    scene.render.filepath = args.out
    bpy.ops.render.render(write_still=True)
    print(f"KIT_RENDER_DONE gpu={gpus} out={args.out} res={rx}x{ry} spp={args.samples}")


if __name__ == "__main__":
    main()
