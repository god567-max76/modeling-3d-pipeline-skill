# -*- coding: utf-8 -*-
"""Unified One-Shot Blender 5.3 Batch Runner for Medium (L2) & Large (L3) Jobs.

Eliminates repeated Blender cold-starts & GPU mutex waits by running:
  Import/Text3D -> Weld/Smooth -> Materials -> Stage1 Cache -> Lighting/AgX/OIDN
  -> Multi-angle PNG renders -> Stage2 .blend -> GLB (S1a/S1b/S2) + FBX + H.264 MP4
all inside ONE headless Blender HIP GPU invocation.

Reuses blender_hip_render_kit.py and blender_pbr_bake_glb.py directly.

CLI usage:
  powershell -ExecutionPolicy Bypass -File _run_blender.ps1 blender_batch_runner.py --config job.json
"""
import argparse
import hashlib
import json
import math
import os
import runpy
import sys
import tempfile
import time

import bpy
import bmesh
from mathutils import Vector

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
import blender_hip_render_kit as kit
import blender_pbr_bake_glb as glb_kit
import blender_geom_kit as geom_kit
import pbr_material_lib as pbr_lib
import env_paths


def _parse_cli():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--config", required=True, help="Path to job.json")
    return p.parse_args(argv)


def _resolve(base_dir: str, path: str) -> str:
    return path if os.path.isabs(path) else os.path.join(base_dir, path)


def _inputs_fingerprint(cfg: dict, base_dir: str) -> str:
    h = hashlib.sha256()
    payload = {
        "inputs": cfg.get("inputs", []),
        "text3d": cfg.get("text3d", []),
        "blender_script": cfg.get("blender_script"),
        "script_args": cfg.get("script_args"),
    }
    h.update(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    for inp in cfg.get("inputs", []):
        fp = _resolve(base_dir, inp["path"])
        if os.path.exists(fp):
            st = os.stat(fp)
            h.update(f"{fp}:{st.st_size}:{int(st.st_mtime)}".encode("utf-8"))
    if cfg.get("blender_script"):
        sp = _resolve(base_dir, cfg["blender_script"])
        if os.path.exists(sp):
            h.update(open(sp, "rb").read())
    return h.hexdigest()


def make_pbr_material(name: str, preset: str, *, base_hex: str | None = None,
                      res: int = 512, normal_scale: float = 1.0,
                      metallic: float | None = None, roughness: float | None = None,
                      coat_weight: float | None = None, coat_roughness: float | None = None,
                      sheen_weight: float | None = None, emission_hex: str | None = None,
                      emission_strength: float | None = None, transmission: float | None = None,
                      ior: float | None = None, cache_dir: str | None = None):
    """Build a crisp glTF-native Principled BSDF material backed by seamless procedural PBR maps."""
    key = str(preset or "").strip().lower()
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    if getattr(m, "node_tree", None) is None:
        m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs[0], out.inputs["Surface"])

    if key == "gem_ruby":
        col = kit.hex_lin(base_hex or "#a80d18")
        bsdf.inputs["Base Color"].default_value = col
        bsdf.inputs["Metallic"].default_value = 0.0
        bsdf.inputs["Roughness"].default_value = 0.05 if roughness is None else float(roughness)
        if "Transmission Weight" in bsdf.inputs:
            bsdf.inputs["Transmission Weight"].default_value = 0.88 if transmission is None else float(transmission)
        if "IOR" in bsdf.inputs:
            bsdf.inputs["IOR"].default_value = 1.77 if ior is None else float(ior)
        if "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = kit.hex_lin(emission_hex or "#c41522")
        if "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = 0.25 if emission_strength is None else float(emission_strength)
        m.diffuse_color = col
        m.metallic = 0.0
        m.roughness = 0.05
        return m

    if key not in pbr_lib.PRESETS:
        raise ValueError(f"Unknown pbr_material_lib preset '{key}'")

    cdir = cache_dir or os.path.join(tempfile.gettempdir(), "modeling_pbr_lib")
    pset = pbr_lib.ensure_pbr_set(key, cdir, res=int(res), base_hex=base_hex)
    hints = pset["hints"]

    def _load_tex(path: str, cs: str):
        im = bpy.data.images.load(path, check_existing=True)
        try:
            im.colorspace_settings.name = cs
        except Exception:
            pass
        tx = nt.nodes.new("ShaderNodeTexImage")
        tx.image = im
        return tx

    # Wire directly (no intermediate Mapping node!) so Blender glTF exporter keeps UV REPEAT cleanly!
    nt.links.new(_load_tex(pset["albedo"], "sRGB").outputs["Color"], bsdf.inputs["Base Color"])
    if metallic is not None:
        bsdf.inputs["Metallic"].default_value = float(metallic)
    else:
        nt.links.new(_load_tex(pset["metallic"], "Non-Color").outputs["Color"], bsdf.inputs["Metallic"])
    if roughness is not None:
        bsdf.inputs["Roughness"].default_value = float(roughness)
    else:
        nt.links.new(_load_tex(pset["roughness"], "Non-Color").outputs["Color"], bsdf.inputs["Roughness"])
    nm = nt.nodes.new("ShaderNodeNormalMap")
    nm.inputs["Strength"].default_value = float(normal_scale)
    nt.links.new(_load_tex(pset["normal"], "Non-Color").outputs["Color"], nm.inputs["Color"])
    nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])

    cw = coat_weight if coat_weight is not None else hints.get("coat_weight")
    if cw is not None and "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = float(cw)
    cr = coat_roughness if coat_roughness is not None else hints.get("coat_roughness")
    if cr is not None and "Coat Roughness" in bsdf.inputs:
        bsdf.inputs["Coat Roughness"].default_value = float(cr)
    sw = sheen_weight if sheen_weight is not None else hints.get("sheen_weight")
    if sw is not None and "Sheen Weight" in bsdf.inputs:
        bsdf.inputs["Sheen Weight"].default_value = float(sw)
    if emission_hex and "Emission Color" in bsdf.inputs:
        bsdf.inputs["Emission Color"].default_value = kit.hex_lin(emission_hex)
    if emission_strength is not None and "Emission Strength" in bsdf.inputs:
        bsdf.inputs["Emission Strength"].default_value = float(emission_strength)
    if transmission is not None and "Transmission Weight" in bsdf.inputs:
        bsdf.inputs["Transmission Weight"].default_value = float(transmission)
    if ior is not None and "IOR" in bsdf.inputs:
        bsdf.inputs["IOR"].default_value = float(ior)

    m.diffuse_color = kit.hex_lin(base_hex or "#888c94")
    m.metallic = float(metallic if metallic is not None else hints.get("metallic", 0.0))
    m.roughness = float(roughness if roughness is not None else hints.get("roughness", 0.4))
    return m


def _weld_and_smooth(obj, angle_deg=38.0):
    if obj.type != "MESH" or obj.data is None or len(obj.data.polygons) == 0:
        return
    me = obj.data
    if "custom_normal" in me.attributes:
        me.attributes.remove(me.attributes["custom_normal"])
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    ang_rad = math.radians(angle_deg)
    for f in bm.faces:
        f.smooth = True
    for e in bm.edges:
        e.smooth = (len(e.link_faces) == 2 and e.calc_face_angle(0.0) <= ang_rad)
    bm.to_mesh(me)
    bm.free()
    me.update()


def _clamp01(v):
    return max(0.0, min(1.0, float(v)))


def _scale_rgba(rgba, factor):
    return (
        _clamp01(rgba[0] * factor),
        _clamp01(rgba[1] * factor),
        _clamp01(rgba[2] * factor),
        1.0,
    )


def _apply_material_dict(obj, mat_cfg: dict):
    if not mat_cfg:
        return
    m_name = mat_cfg.get("name", f"Mat_{obj.name}")
    m = bpy.data.materials.get(m_name) or bpy.data.materials.new(m_name)
    if getattr(m, "node_tree", None) is None:
        m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs[0], out.inputs["Surface"])

    preset = str(mat_cfg.get("preset", "") or "").strip().lower()
    raw_hex = mat_cfg.get("base_color_hex") or mat_cfg.get("color_hex")
    if preset in pbr_lib.PRESETS or preset == "gem_ruby":
        m = make_pbr_material(
            mat_cfg.get("name", f"Mat_{preset}_{obj.name}"),
            preset,
            base_hex=raw_hex,
            res=int(mat_cfg.get("tex_res", 512)),
            normal_scale=float(mat_cfg.get("normal_scale", 1.0)),
            metallic=(float(mat_cfg["metallic"]) if "metallic" in mat_cfg else None),
            roughness=(float(mat_cfg["roughness"]) if "roughness" in mat_cfg else None),
            coat_weight=(float(mat_cfg["coat_weight"]) if "coat_weight" in mat_cfg else None),
            coat_roughness=(float(mat_cfg["coat_roughness"]) if "coat_roughness" in mat_cfg else None),
            sheen_weight=(float(mat_cfg["sheen_weight"]) if "sheen_weight" in mat_cfg else None),
            emission_hex=mat_cfg.get("emission_hex"),
            emission_strength=(float(mat_cfg["emission_strength"]) if "emission_strength" in mat_cfg else None),
            transmission=(float(mat_cfg["transmission"]) if "transmission" in mat_cfg else None),
            ior=(float(mat_cfg["ior"]) if "ior" in mat_cfg else None),
        )
        obj.data.materials.clear()
        obj.data.materials.append(m)
        return

    preset_defaults = {
        "brushed_metal": ("#b8c0cc", 0.92, 0.26),
        "anodized": ("#3a4252", 0.85, 0.32),
        "wood_grain": ("#8f5d38", 0.0, 0.48),
        "walnut": ("#4a2e1b", 0.0, 0.45),
        "oak": ("#c49a6c", 0.0, 0.50),
        "ceramic": ("#ebe8e1", 0.0, 0.14),
        "frosted_glass": ("#e4eef5", 0.0, 0.28),
        "hammered_iron": ("#2f343c", 0.88, 0.42),
        "stylized_toon": ("#5c7fa8", 0.0, 0.65),
    }
    def_hex, def_met, def_rgh = preset_defaults.get(preset, ("#b0b6c0", 0.0, 0.4))
    col = kit.hex_lin(raw_hex if raw_hex else def_hex)
    metallic = float(mat_cfg["metallic"]) if "metallic" in mat_cfg else def_met
    roughness = float(mat_cfg["roughness"]) if "roughness" in mat_cfg else def_rgh

    bsdf.inputs["Base Color"].default_value = col
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness

    if preset == "brushed_metal":
        tc = nt.nodes.new("ShaderNodeTexCoord")
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Scale"].default_value = (42.0, 2.5, 2.5)
        ns = nt.nodes.new("ShaderNodeTexNoise")
        ns.inputs["Scale"].default_value = 6.0
        ns.inputs["Detail"].default_value = 8.0
        ns.inputs["Roughness"].default_value = 0.65
        nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
        nt.links.new(mp.outputs["Vector"], ns.inputs["Vector"])
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.inputs[1].default_value = 0.25
        mr.inputs[2].default_value = 0.75
        mr.inputs[3].default_value = _clamp01(roughness * 0.72)
        mr.inputs[4].default_value = _clamp01(roughness * 1.32)
        nt.links.new(ns.outputs["Fac"], mr.inputs["Value"])
        nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])
        bmp = nt.nodes.new("ShaderNodeBump")
        bmp.inputs["Strength"].default_value = 0.05
        bmp.inputs["Distance"].default_value = 0.004
        nt.links.new(ns.outputs["Fac"], bmp.inputs["Height"])
        nt.links.new(bmp.outputs["Normal"], bsdf.inputs["Normal"])
    elif preset == "anodized":
        tc = nt.nodes.new("ShaderNodeTexCoord")
        ns = nt.nodes.new("ShaderNodeTexNoise")
        ns.inputs["Scale"].default_value = 180.0
        ns.inputs["Detail"].default_value = 6.0
        nt.links.new(tc.outputs["Object"], ns.inputs["Vector"])
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.inputs[1].default_value = 0.2
        mr.inputs[2].default_value = 0.8
        mr.inputs[3].default_value = _clamp01(roughness * 0.85)
        mr.inputs[4].default_value = _clamp01(roughness * 1.18)
        nt.links.new(ns.outputs["Fac"], mr.inputs["Value"])
        nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])
        bmp = nt.nodes.new("ShaderNodeBump")
        bmp.inputs["Strength"].default_value = 0.025
        bmp.inputs["Distance"].default_value = 0.002
        nt.links.new(ns.outputs["Fac"], bmp.inputs["Height"])
        nt.links.new(bmp.outputs["Normal"], bsdf.inputs["Normal"])
        if "coat_weight" not in mat_cfg and "Coat Weight" in bsdf.inputs:
            bsdf.inputs["Coat Weight"].default_value = 0.15
    elif preset in ("wood_grain", "walnut", "oak"):
        if preset == "walnut" and not raw_hex:
            light_c, dark_c = kit.hex_lin("#603c24"), kit.hex_lin("#2b180c")
        elif preset == "oak" and not raw_hex:
            light_c, dark_c = kit.hex_lin("#d4ac7d"), kit.hex_lin("#8f6840")
        else:
            light_c, dark_c = _scale_rgba(col, 1.16), _scale_rgba(col, 0.56)
        tc = nt.nodes.new("ShaderNodeTexCoord")
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Scale"].default_value = (1.6, 1.6, 10.0)
        wv = nt.nodes.new("ShaderNodeTexWave")
        wv.wave_type = "RINGS"
        wv.rings_direction = "Z"
        wv.inputs["Scale"].default_value = 4.5
        wv.inputs["Distortion"].default_value = 6.5
        wv.inputs["Detail"].default_value = 6.0
        nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
        nt.links.new(mp.outputs["Vector"], wv.inputs["Vector"])
        cr = nt.nodes.new("ShaderNodeValToRGB")
        cr.color_ramp.elements[0].position = 0.25
        cr.color_ramp.elements[0].color = dark_c
        cr.color_ramp.elements[1].position = 0.78
        cr.color_ramp.elements[1].color = light_c
        nt.links.new(wv.outputs["Fac"], cr.inputs["Fac"])
        nt.links.new(cr.outputs["Color"], bsdf.inputs["Base Color"])
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.inputs[3].default_value = _clamp01(roughness * 0.78)
        mr.inputs[4].default_value = _clamp01(roughness * 1.25)
        nt.links.new(wv.outputs["Fac"], mr.inputs["Value"])
        nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])
        bmp = nt.nodes.new("ShaderNodeBump")
        bmp.inputs["Strength"].default_value = 0.06
        bmp.inputs["Distance"].default_value = 0.005
        nt.links.new(wv.outputs["Fac"], bmp.inputs["Height"])
        nt.links.new(bmp.outputs["Normal"], bsdf.inputs["Normal"])
    elif preset == "ceramic":
        tc = nt.nodes.new("ShaderNodeTexCoord")
        ns = nt.nodes.new("ShaderNodeTexNoise")
        ns.inputs["Scale"].default_value = 95.0
        ns.inputs["Detail"].default_value = 4.0
        nt.links.new(tc.outputs["Object"], ns.inputs["Vector"])
        bmp = nt.nodes.new("ShaderNodeBump")
        bmp.inputs["Strength"].default_value = 0.015
        bmp.inputs["Distance"].default_value = 0.002
        nt.links.new(ns.outputs["Fac"], bmp.inputs["Height"])
        nt.links.new(bmp.outputs["Normal"], bsdf.inputs["Normal"])
        if "coat_weight" not in mat_cfg and "Coat Weight" in bsdf.inputs:
            bsdf.inputs["Coat Weight"].default_value = 0.65
        if "Coat Roughness" in bsdf.inputs:
            bsdf.inputs["Coat Roughness"].default_value = 0.06
        if "subsurface_weight" not in mat_cfg and "Subsurface Weight" in bsdf.inputs:
            bsdf.inputs["Subsurface Weight"].default_value = 0.05
    elif preset == "frosted_glass":
        if "transmission" not in mat_cfg and "Transmission Weight" in bsdf.inputs:
            bsdf.inputs["Transmission Weight"].default_value = 0.92
        if "ior" not in mat_cfg and "IOR" in bsdf.inputs:
            bsdf.inputs["IOR"].default_value = 1.48
        tc = nt.nodes.new("ShaderNodeTexCoord")
        ns = nt.nodes.new("ShaderNodeTexNoise")
        ns.inputs["Scale"].default_value = 140.0
        ns.inputs["Detail"].default_value = 6.0
        nt.links.new(tc.outputs["Object"], ns.inputs["Vector"])
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.inputs[3].default_value = _clamp01(roughness * 0.78)
        mr.inputs[4].default_value = _clamp01(roughness * 1.28)
        nt.links.new(ns.outputs["Fac"], mr.inputs["Value"])
        nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])
        bmp = nt.nodes.new("ShaderNodeBump")
        bmp.inputs["Strength"].default_value = 0.03
        bmp.inputs["Distance"].default_value = 0.002
        nt.links.new(ns.outputs["Fac"], bmp.inputs["Height"])
        nt.links.new(bmp.outputs["Normal"], bsdf.inputs["Normal"])
    elif preset == "hammered_iron":
        tc = nt.nodes.new("ShaderNodeTexCoord")
        vr = nt.nodes.new("ShaderNodeTexVoronoi")
        vr.feature = "F1"
        vr.inputs["Scale"].default_value = 28.0
        nt.links.new(tc.outputs["Object"], vr.inputs["Vector"])
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.inputs[3].default_value = _clamp01(roughness * 0.75)
        mr.inputs[4].default_value = _clamp01(roughness * 1.25)
        nt.links.new(vr.outputs["Distance"], mr.inputs["Value"])
        nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])
        bmp = nt.nodes.new("ShaderNodeBump")
        bmp.inputs["Strength"].default_value = 0.06
        bmp.inputs["Distance"].default_value = 0.003
        nt.links.new(vr.outputs["Distance"], bmp.inputs["Height"])
        nt.links.new(bmp.outputs["Normal"], bsdf.inputs["Normal"])
    elif preset == "stylized_toon":
        lw = nt.nodes.new("ShaderNodeLayerWeight")
        lw.inputs["Blend"].default_value = 0.25
        mx = nt.nodes.new("ShaderNodeMix")
        mx.data_type = "RGBA"
        mx.blend_type = "SCREEN"
        mx.inputs[6].default_value = col
        mx.inputs[7].default_value = _scale_rgba(col, 1.35)
        nt.links.new(lw.outputs["Facing"], mx.inputs[0])
        nt.links.new(mx.outputs[2], bsdf.inputs["Base Color"])
        if "Specular IOR Level" in bsdf.inputs:
            bsdf.inputs["Specular IOR Level"].default_value = 0.25
        if "sheen_weight" not in mat_cfg and "Sheen Weight" in bsdf.inputs:
            bsdf.inputs["Sheen Weight"].default_value = 0.18

    # Explicit scalar PBR overrides (100% backward compatible + new keys)
    if "transmission" in mat_cfg and "Transmission Weight" in bsdf.inputs:
        bsdf.inputs["Transmission Weight"].default_value = float(mat_cfg["transmission"])
    if "ior" in mat_cfg and "IOR" in bsdf.inputs:
        bsdf.inputs["IOR"].default_value = float(mat_cfg["ior"])
    if "coat_weight" in mat_cfg and "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = float(mat_cfg["coat_weight"])
    if "coat_roughness" in mat_cfg and "Coat Roughness" in bsdf.inputs:
        bsdf.inputs["Coat Roughness"].default_value = float(mat_cfg["coat_roughness"])
    if "subsurface_weight" in mat_cfg and "Subsurface Weight" in bsdf.inputs:
        bsdf.inputs["Subsurface Weight"].default_value = float(mat_cfg["subsurface_weight"])
    if "subsurface_radius" in mat_cfg and "Subsurface Radius" in bsdf.inputs:
        sr = mat_cfg["subsurface_radius"]
        if isinstance(sr, (list, tuple)) and len(sr) >= 3:
            bsdf.inputs["Subsurface Radius"].default_value = (float(sr[0]), float(sr[1]), float(sr[2]))
    if "sheen_weight" in mat_cfg and "Sheen Weight" in bsdf.inputs:
        bsdf.inputs["Sheen Weight"].default_value = float(mat_cfg["sheen_weight"])
    if "emission_hex" in mat_cfg and "Emission Color" in bsdf.inputs:
        bsdf.inputs["Emission Color"].default_value = kit.hex_lin(mat_cfg["emission_hex"])
    if "emission_strength" in mat_cfg and "Emission Strength" in bsdf.inputs:
        bsdf.inputs["Emission Strength"].default_value = float(mat_cfg["emission_strength"])

    m.diffuse_color = col
    m.metallic = metallic
    m.roughness = roughness
    if mat_cfg.get("texture_dir"):
        kit.load_pbr_texture_set(
            m, mat_cfg["texture_dir"],
            tile_size_m=float(mat_cfg.get("tile_size_m", 0.5)),
            obj_scale=float(mat_cfg.get("obj_scale", 1.0)),
        )
    obj.data.materials.clear()
    obj.data.materials.append(m)


def _import_stage1(cfg: dict, base_dir: str):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    imported = []
    for inp in cfg.get("inputs", []):
        fp = _resolve(base_dir, inp["path"])
        ext = os.path.splitext(fp)[1].lower()
        before = set(bpy.data.objects)
        if ext in (".glb", ".gltf"):
            bpy.ops.import_scene.gltf(filepath=fp)
        elif ext == ".obj":
            sc = float(inp.get("scale", 1.0))
            bpy.ops.wm.obj_import(filepath=fp, forward_axis="Y", up_axis="Z", global_scale=sc)
        elif ext == ".fbx":
            bpy.ops.import_scene.fbx(filepath=fp)
        elif ext == ".stl":
            sc = float(inp.get("scale", 1.0))
            bpy.ops.wm.stl_import(filepath=fp, global_scale=sc)
        else:
            raise ValueError(f"Unsupported input extension: {ext}")
        new_objs = [o for o in bpy.data.objects if o not in before]
        has_armature = any(o.type == "ARMATURE" for o in new_objs)
        if has_armature and ext in (".glb", ".gltf"):
            # Drop Blender glTF importer's spurious bone-display Icosphere helper mesh
            for ho in [o for o in new_objs if o.type == "MESH" and o.name.lower().startswith("icosphere")]:
                bpy.data.objects.remove(ho, do_unlink=True)
            new_objs = [o for o in bpy.data.objects if o not in before]
        new_meshes = [o for o in new_objs if o.type == "MESH"]
        scaled_objs = []
        if inp.get("scale") and ext in (".glb", ".gltf", ".fbx"):
            s = float(inp["scale"])
            if abs(s - 1.0) > 1e-6:
                for o in new_meshes:
                    o.scale = (o.scale.x * s, o.scale.y * s, o.scale.z * s)
                    scaled_objs.append(o)
        if scaled_objs:
            bpy.ops.object.select_all(action="DESELECT")
            for o in scaled_objs:
                o.select_set(True)
            bpy.context.view_layer.objects.active = scaled_objs[0]
            bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

        for o in new_meshes:
            if inp.get("weld", True):
                _weld_and_smooth(o, angle_deg=float(inp.get("smooth_angle_deg", 38.0)))
            if inp.get("material"):
                _apply_material_dict(o, inp["material"])
        imported.extend(new_meshes)

    for td in cfg.get("text3d", []):
        bpy.ops.object.text_add(location=tuple(td.get("location", [0.0, 0.0, 0.0])))
        to = bpy.context.active_object
        to.name = td.get("name", "Text3D")
        to.data.body = td["body"]
        to.data.size = float(td.get("size", 0.5))
        to.data.extrude = float(td.get("extrude", 0.06))
        to.data.bevel_depth = float(td.get("bevel_depth", 0.008))
        to.data.bevel_resolution = int(td.get("bevel_resolution", 3))
        to.data.align_x = "CENTER"
        to.data.align_y = "CENTER"
        fp = td.get("font")
        if not fp or not os.path.exists(fp):
            if any(ord(ch) > 127 for ch in td.get("body", "")):
                fp = env_paths.find_cjk_font()
        if fp and os.path.exists(fp):
            to.data.font = bpy.data.fonts.load(fp)
        rot_deg = td.get("rot_deg", [90.0, 0.0, 0.0])
        to.rotation_euler = tuple(math.radians(v) for v in rot_deg)
        bpy.ops.object.select_all(action="DESELECT")
        to.select_set(True)
        bpy.context.view_layer.objects.active = to
        bpy.ops.object.convert(target="MESH")
        mo = bpy.context.view_layer.objects.active
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
        _weld_and_smooth(mo, angle_deg=float(td.get("smooth_angle_deg", 38.0)))
        _apply_material_dict(mo, td.get("material", {"color_hex": "#cfd5e0", "metallic": 0.88, "roughness": 0.24}))
        imported.append(mo)

    return imported


def _render_mp4(scene, target_objs, mp4_cfg: dict, base_dir: str, preset_exp: float,
                default_fstop: float = 0.0, transparent_bg: bool = False):
    out_mp4 = _resolve(base_dir, mp4_cfg["out"])
    os.makedirs(os.path.dirname(os.path.abspath(out_mp4)), exist_ok=True)
    frames = max(1, int(mp4_cfg.get("frames", 24)))
    fps = max(1, int(mp4_cfg.get("fps", 12)))
    rx, ry = [int(v) for v in mp4_cfg.get("res", "640x480").lower().split("x")]
    # H.264 yuv420p requires even dimensions
    rx = max(2, rx & ~1)
    ry = max(2, ry & ~1)
    spp = int(mp4_cfg.get("samples", 16))
    az0 = float(mp4_cfg.get("azimuth_start", 0.0))
    az1 = float(mp4_cfg.get("azimuth_end", 360.0))
    el = float(mp4_cfg.get("elevation", 18.0))
    lens = float(mp4_cfg.get("lens", 55.0))
    margin = float(mp4_cfg.get("margin", 1.24))
    fstop = float(mp4_cfg.get("fstop", default_fstop))
    mode = str(mp4_cfg.get("mode", "orbit")).strip().lower()
    if mode not in ("orbit", "turntable"):
        raise ValueError(f"Unsupported mp4.mode '{mode}' (expected 'orbit' or 'turntable')")

    kit.setup_agx_oidn(scene, samples=spp, exposure=preset_exp)
    mn, mx = kit.compute_world_bbox(target_objs)
    center = (mn + mx) * 0.5
    cam_obj, _, dist = kit.auto_frame_camera(
        scene, target_objs, name="Runner_OrbitCam",
        azimuth_deg=az0, elevation_deg=el, lens_mm=lens, margin=margin,
        fstop=fstop, res_x=rx, res_y=ry,
    )
    cam_obj.animation_data_clear()

    pivot = None
    saved_state = []
    prev_interp = bpy.context.preferences.edit.keyframe_new_interpolation_type
    try:
        bpy.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"
        if mode == "turntable":
            pivot = bpy.data.objects.new("Runner_TurntablePivot", None)
            scene.collection.objects.link(pivot)
            pivot.location = center
            pivot.rotation_euler = (0.0, 0.0, 0.0)
            bpy.context.view_layer.update()
            for o in target_objs:
                saved_state.append((o, o.parent, o.matrix_parent_inverse.copy(), o.matrix_world.copy()))
            # Parent only top-level target objects not already parented to another target_obj
            target_set = set(target_objs)
            for o in target_objs:
                if o.parent not in target_set:
                    mw = o.matrix_world.copy()
                    o.parent = pivot
                    o.matrix_parent_inverse = pivot.matrix_world.inverted()
                    o.matrix_world = mw
            for fi in range(1, frames + 1):
                frac = (fi - 1) / max(1, frames)
                pivot.rotation_euler = (0.0, 0.0, math.radians((az1 - az0) * frac))
                pivot.keyframe_insert(data_path="rotation_euler", frame=fi)
        else:
            el_r = math.radians(el)
            for fi in range(1, frames + 1):
                frac = (fi - 1) / max(1, frames)
                az = math.radians(az0 + (az1 - az0) * frac)
                cam_dir = Vector((math.sin(az) * math.cos(el_r), -math.cos(az) * math.cos(el_r), math.sin(el_r))).normalized()
                cam_obj.location = center + cam_dir * dist
                cam_obj.rotation_euler = (center - cam_obj.location).to_track_quat("-Z", "Y").to_euler()
                cam_obj.keyframe_insert(data_path="location", frame=fi)
                cam_obj.keyframe_insert(data_path="rotation_euler", frame=fi)

        scene.frame_start = 1
        scene.frame_end = frames
        scene.render.fps = fps
        # Blender 5.3 mandatory order: media_type='VIDEO' FIRST, then MPEG4/H264!
        scene.render.image_settings.media_type = "VIDEO"
        scene.render.ffmpeg.format = "MPEG4"
        scene.render.ffmpeg.codec = "H264"
        scene.render.ffmpeg.constant_rate_factor = "MEDIUM"
        if hasattr(scene.render.ffmpeg, "audio_codec"):
            scene.render.ffmpeg.audio_codec = "NONE"
        if hasattr(scene.render.ffmpeg, "gopsize"):
            scene.render.ffmpeg.gopsize = max(1, min(fps, 12))
        scene.render.filepath = out_mp4
        bpy.ops.render.render(animation=True)
    finally:
        bpy.context.preferences.edit.keyframe_new_interpolation_type = prev_interp
        if pivot is not None:
            for o, orig_parent, orig_inv, orig_mw in saved_state:
                o.parent = orig_parent
                o.matrix_parent_inverse = orig_inv
                o.matrix_world = orig_mw
            bpy.data.objects.remove(pivot, do_unlink=True)
        # Restore image mode so any subsequent still renders won't write video
        scene.render.image_settings.media_type = "IMAGE"
        scene.render.image_settings.file_format = "PNG"
        scene.render.image_settings.color_mode = "RGBA" if transparent_bg else "RGB"
    return out_mp4


def main():
    t_start = time.perf_counter()
    args = _parse_cli()
    cfg_path = os.path.abspath(args.config)
    with open(cfg_path, "r", encoding="utf-8-sig") as f:
        cfg = json.load(f)
    base_dir = os.path.abspath(cfg.get("work_dir") or os.path.dirname(cfg_path))
    os.makedirs(base_dir, exist_ok=True)

    # --- Stage 1: Import / Cache ---
    t1 = time.perf_counter()
    stage1_rel = cfg.get("stage1_blend")
    stage1_path = _resolve(base_dir, stage1_rel) if stage1_rel else None
    sha_path = (stage1_path + ".sha256") if stage1_path else None
    fp_hash = _inputs_fingerprint(cfg, base_dir)
    cache_hit = False

    if cfg.get("use_cached_stage1", True) and stage1_path and os.path.exists(stage1_path) and os.path.exists(sha_path):
        old_hash = open(sha_path, "r", encoding="utf-8").read().strip()
        if old_hash == fp_hash:
            bpy.ops.wm.open_mainfile(filepath=stage1_path)
            cache_hit = True

    if not cache_hit:
        if cfg.get("blender_script"):
            bpy.ops.wm.read_factory_settings(use_empty=True)
            sp = _resolve(base_dir, cfg["blender_script"])
            ns = runpy.run_path(sp, run_name="blender_job_builder")
            if callable(ns.get("build_scene")):
                ns["build_scene"](
                    cfg=cfg,
                    base_dir=base_dir,
                    script_args=cfg.get("script_args") or {},
                    make_pbr_material=make_pbr_material,
                    geom_kit=geom_kit,
                    render_kit=kit,
                )
        else:
            _import_stage1(cfg, base_dir)
        if stage1_path:
            bpy.ops.wm.save_as_mainfile(filepath=stage1_path)
            with open(sha_path, "w", encoding="utf-8") as f:
                f.write(fp_hash)

    scene = bpy.context.scene
    gpus = kit.enable_gpu(scene)
    backdrop_names = cfg.get("backdrop_names")
    target_objs = [
        o for o in bpy.data.objects
        if o.type == "MESH" and not kit.is_backdrop_mesh(o, extra_names=backdrop_names)
    ]
    if not target_objs:
        raise RuntimeError("No target mesh objects found after Stage 1 import")
    import_sec = round(time.perf_counter() - t1, 2)

    # --- Stage 2: Lighting, LookDev & Multi-Angle Renders ---
    t2 = time.perf_counter()
    preset = cfg.get("preset", "studio_cyclorama")
    transparent_bg = bool(cfg.get("transparent_bg", False))
    shadow_catcher = bool(cfg.get("shadow_catcher", False))
    add_backdrop = bool(cfg.get("add_backdrop", True)) and (not transparent_bg or shadow_catcher)

    hdri_cfg = cfg.get("hdri") or {}
    hdri_path = None
    if isinstance(hdri_cfg, str):
        hdri_path = _resolve(base_dir, hdri_cfg) if os.path.exists(_resolve(base_dir, hdri_cfg)) else kit.ensure_polyhaven_hdri(hdri_cfg)
    elif isinstance(hdri_cfg, dict) and hdri_cfg:
        if hdri_cfg.get("path"):
            cand = _resolve(base_dir, hdri_cfg["path"])
            if os.path.exists(cand):
                hdri_path = cand
        if hdri_path is None and hdri_cfg.get("polyhaven_id"):
            hdri_path = kit.ensure_polyhaven_hdri(
                hdri_cfg["polyhaven_id"],
                resolution=str(hdri_cfg.get("resolution", "1k")),
            )

    art_dir = str(cfg.get("art_direction", "") or "").strip().lower()
    ad_defaults = {}
    if art_dir:
        ad_defaults = kit.apply_art_direction(
            scene, target_objs, art_dir, add_backdrop=add_backdrop, shadow_catcher=shadow_catcher,
            hdri_path=hdri_path,
            hdri_strength=float(hdri_cfg.get("strength", 0.65)) if isinstance(hdri_cfg, dict) else 0.65,
            hdri_rot_deg=float(hdri_cfg.get("rot_deg", 0.0)) if isinstance(hdri_cfg, dict) else 0.0,
        )
        auto_exp = ad_defaults["exposure"]
    else:
        auto_exp = kit.apply_lighting_preset(
            scene, target_objs, preset, add_backdrop=add_backdrop, shadow_catcher=shadow_catcher,
            hdri_path=hdri_path,
            hdri_strength=float(hdri_cfg.get("strength", 0.9)) if isinstance(hdri_cfg, dict) else 0.9,
            hdri_rot_deg=float(hdri_cfg.get("rot_deg", 0.0)) if isinstance(hdri_cfg, dict) else 0.0,
        )

    realism_mode = str(cfg.get("realism", ad_defaults.get("realism", "clean")) or "clean").strip().lower()
    if realism_mode not in ("", "clean", "off", "none"):
        mn_r, mx_r = kit.compute_world_bbox(target_objs)
        obj_rad = max(0.05, (mx_r - mn_r).length * 0.5)
        r_mats = {sl.material for o in target_objs for sl in o.material_slots if sl.material}
        for rm in r_mats:
            kit.apply_realism_pass(rm, mode=realism_mode, obj_radius=obj_rad)
    if transparent_bg:
        scene.render.film_transparent = True
        if not shadow_catcher:
            for o in bpy.data.objects:
                if kit.is_backdrop_mesh(o, extra_names=backdrop_names):
                    o.hide_render = True
    else:
        scene.render.film_transparent = False

    exp = float(cfg["exposure"]) if cfg.get("exposure") is not None else auto_exp
    agx_look = str(cfg.get("look") or ad_defaults.get("look") or "AgX - Punchy")
    res_scale = float(cfg.get("res_scale", 1.0))
    rx, ry = [int(v) for v in cfg.get("res", "960x720").lower().split("x")]
    rx = max(2, int(round(rx * res_scale)))
    ry = max(2, int(round(ry * res_scale)))
    samples = int(cfg.get("samples", 48))
    default_fstop = float(cfg.get("fstop", 0.0))

    kit.setup_agx_oidn(scene, samples=samples, exposure=exp, look=agx_look)
    scene.render.image_settings.media_type = "IMAGE"
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA" if transparent_bg else "RGB"

    render_specs = list(cfg.get("renders", []))
    angle_pack = str(cfg.get("angle_pack", "") or "").strip().lower()
    if angle_pack == "six_view" and not render_specs:
        pk_dir = _resolve(base_dir, cfg.get("angle_pack_dir", "."))
        render_specs = [
            {"out": os.path.join(pk_dir, "view_front.png"), "azimuth": 0, "elevation": 10},
            {"out": os.path.join(pk_dir, "view_right.png"), "azimuth": 90, "elevation": 10},
            {"out": os.path.join(pk_dir, "view_back.png"), "azimuth": 180, "elevation": 12},
            {"out": os.path.join(pk_dir, "view_left.png"), "azimuth": 270, "elevation": 10},
            {"out": os.path.join(pk_dir, "view_top34.png"), "azimuth": 35, "elevation": 42},
            {"out": os.path.join(pk_dir, "view_bottom34.png"), "azimuth": -145, "elevation": -28},
        ]

    rendered = []
    backdrop_objs = [o for o in bpy.data.objects if kit.is_backdrop_mesh(o, extra_names=backdrop_names)]
    # Keep BVH/textures resident in VRAM across multi-angle shots (huge speedup on six_view / hero4!)
    # Only enable when all shots share the same backdrop visibility state.
    can_persist = len(render_specs) > 1 and all(
        not bool(rv.get("hide_backdrop", float(rv.get("elevation", ad_defaults.get("elevation", 18.0))) < 0.0))
        for rv in render_specs
    )
    if hasattr(scene.render, "use_persistent_data"):
        scene.render.use_persistent_data = can_persist
    for rv in render_specs:
        out_png = _resolve(base_dir, rv["out"])
        os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
        if "res" in rv:
            vrx, vry = [int(v) for v in rv["res"].lower().split("x")]
            vrx = max(2, int(round(vrx * res_scale)))
            vry = max(2, int(round(vry * res_scale)))
        else:
            vrx, vry = rx, ry
        el_deg = float(rv.get("elevation", ad_defaults.get("elevation", 18.0)))
        az_deg = float(rv.get("azimuth", ad_defaults.get("azimuth", 30.0)))
        lens_mm = float(rv.get("lens", ad_defaults.get("lens", 55.0)))
        margin_v = float(rv.get("margin", ad_defaults.get("margin", 1.24)))
        hide_bd = bool(rv.get("hide_backdrop", el_deg < 0.0))
        saved_bd = []
        if hide_bd and backdrop_objs:
            for bo in backdrop_objs:
                saved_bd.append((bo, bo.hide_render))
                bo.hide_render = True
        scene.cycles.samples = int(rv.get("samples", samples))
        focus_tokens = [str(x).lower() for x in (rv.get("focus_parts") or [])]
        frame_objs = target_objs
        if focus_tokens:
            matched = [o for o in target_objs if any(tok in o.name.lower() for tok in focus_tokens)]
            if matched:
                frame_objs = matched
        kit.auto_frame_camera(
            scene, frame_objs, name="Runner_Cam",
            azimuth_deg=az_deg,
            elevation_deg=el_deg,
            lens_mm=lens_mm,
            margin=margin_v,
            fstop=float(rv.get("fstop", default_fstop)),
            res_x=vrx, res_y=vry,
        )
        scene.render.filepath = out_png
        try:
            bpy.ops.render.render(write_still=True)
        finally:
            for bo, prev_hr in saved_bd:
                bo.hide_render = prev_hr
        rendered.append(out_png)

    mats = {sl.material for o in target_objs for sl in o.material_slots if sl.material}
    glb_kit.sync_viewport_colors(mats)
    kit.set_viewport_material_preview()
    stage2_rel = cfg.get("stage2_blend")
    stage2_path = _resolve(base_dir, stage2_rel) if stage2_rel else None
    if stage2_path:
        bpy.ops.wm.save_as_mainfile(filepath=stage2_path)
    render_sec = round(time.perf_counter() - t2, 2)

    # --- Stage 3: Single-Pass Multi-Format Exports ---
    t3 = time.perf_counter()
    exports_cfg = cfg.get("exports", {})
    exported = {}

    if "mp4" in exports_cfg:
        if hasattr(scene.render, "use_persistent_data"):
            scene.render.use_persistent_data = True
        exported["mp4"] = _render_mp4(
            scene, target_objs, exports_cfg["mp4"], base_dir, exp,
            default_fstop=default_fstop, transparent_bg=transparent_bg,
        )
    # Always disable persistent_data before any mesh join/bake so Cycles rebuilds clean BVH!
    if hasattr(scene.render, "use_persistent_data"):
        scene.render.use_persistent_data = False

    if "fbx" in exports_cfg or "glb" in exports_cfg:
        # Convert modifiers & ensure box UVs in memory before FBX / GLB export
        for o in target_objs:
            if o.data is None or len(o.data.polygons) == 0:
                continue
            if len(o.modifiers) > 0:
                bpy.ops.object.select_all(action="DESELECT")
                o.select_set(True)
                bpy.context.view_layer.objects.active = o
                bpy.ops.object.convert(target="MESH")
            glb_kit.ensure_box_uvs(o, tile=3.0)

    if "fbx" in exports_cfg:
        out_fbx = _resolve(base_dir, exports_cfg["fbx"]["out"])
        os.makedirs(os.path.dirname(os.path.abspath(out_fbx)), exist_ok=True)
        bpy.ops.object.select_all(action="DESELECT")
        for o in target_objs:
            o.select_set(True)
        bpy.ops.export_scene.fbx(
            filepath=out_fbx,
            use_selection=True,
            apply_scale_options="FBX_SCALE_ALL",
            path_mode="COPY",
            embed_textures=True,
        )
        exported["fbx"] = out_fbx

    if "glb" in exports_cfg:
        gcfg = exports_cfg["glb"]
        out_glb = _resolve(base_dir, gcfg["out"])
        os.makedirs(os.path.dirname(os.path.abspath(out_glb)), exist_ok=True)
        ao_mode = gcfg.get("ao_mode", "tiled")
        ao_domain = gcfg.get("ao_domain", cfg.get("ao_domain", "CORNER"))
        if ao_mode == "full":
            atlas_dir = os.path.splitext(out_glb)[0] + "_atlas"
            exp_objs = glb_kit.bake_joined_atlas(scene, target_objs, atlas_dir, res=int(gcfg.get("atlas_res", 2048)), samples=4)
            vc_mode = None
        elif ao_mode == "tiled":
            for m in mats:
                glb_kit.make_gltf_safe_direct(m, multiply_vcolor=False)
            exp_objs = target_objs
            vc_mode = None
        elif ao_mode == "fast":
            hero_ao_objs = glb_kit.bake_selective_vertex_ao(scene, target_objs, samples=4, ao_domain=ao_domain)
            hero_ao_mats = {sl.material for o in hero_ao_objs for sl in o.material_slots if sl.material}
            for m in mats:
                glb_kit.make_gltf_safe_direct(m, multiply_vcolor=(m in hero_ao_mats))
            exp_objs = target_objs
            vc_mode = glb_kit.get_best_vcolor_mode()
        else:
            for m in mats:
                glb_kit.make_gltf_safe_direct(m, multiply_vcolor=False)
            exp_objs = target_objs
            vc_mode = None
        bpy.ops.object.select_all(action="DESELECT")
        for o in exp_objs:
            o.select_set(True)
        kw = dict(
            filepath=out_glb, use_selection=True, export_format="GLB",
            export_apply=True, export_yup=True, export_texcoords=True,
            export_normals=True, export_materials="EXPORT", export_image_format="AUTO",
        )
        if vc_mode is not None:
            kw["export_vertex_color"] = vc_mode
        bpy.ops.export_scene.gltf(**kw)
        glb_kit.assert_glb_colors(out_glb)
        exported["glb"] = out_glb

        if exports_cfg.get("html"):
            hcfg = exports_cfg["html"] if isinstance(exports_cfg["html"], dict) else {}
            out_html = _resolve(base_dir, hcfg.get("out") or (os.path.splitext(out_glb)[0] + "_preview.html"))
            import glb_live_preview as _glp
            ref_specs = [f"{os.path.splitext(os.path.basename(rp))[0]}={rp}" for rp in rendered] if hcfg.get("include_refs", True) else []
            preset = hcfg.get("preset") or cfg.get("art_direction", "luxury_dark")
            if preset not in _glp.VALID_PRESETS:
                preset = "luxury_dark"
            b_info = _glp.bundle_standalone_html(
                out_glb, out_html,
                title=str(hcfg.get("title") or cfg.get("name", "3D 模型预览")),
                preset=preset,
                refs=ref_specs,
                embed_refs=bool(hcfg.get("include_refs", True)),
            )
            exported["html"] = b_info["html"]

    export_sec = round(time.perf_counter() - t3, 2)
    summary = {
        "name": cfg.get("name", "job"),
        "gpu": gpus,
        "stage1_cache_hit": cache_hit,
        "target_meshes": len(target_objs),
        "renders": rendered,
        "exports": exported,
        "stage2_blend": stage2_path,
        "import_sec": import_sec,
        "render_sec": render_sec,
        "export_sec": export_sec,
        "total_sec": round(time.perf_counter() - t_start, 2),
    }
    print("RUNNER_JSON:" + json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
