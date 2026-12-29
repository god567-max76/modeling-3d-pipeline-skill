# -*- coding: utf-8 -*-
"""Reusable Blender 5.3 Full-Color glTF 2.0 Exporter & Validator.
Implements empirical Track 4 + Li Xingyun lessons:
- Strategy 'off'  (S1a): fastest direct glTF-native Principled BSDF export (~0.5 s)
- Strategy 'fast' (S1b, DEFAULT): direct glTF PBR + selective 4-spp Vertex AO on hero meshes
- Strategy 'full' (S2): Smart UV Pack -> JOIN into single mesh -> EMIT-override bake (safe for Metallic=1 & unlinked white Emission) -> 2K ORM atlas
- Optional --fix-viewport writes diffuse_color + VIEW_3D MATERIAL preview to source .blend
- Mandatory GLB JSON chunk assertion (0 materials missing BOTH baseColorFactor and baseColorTexture)
- Optional --verify-png clean empty-scene re-import render check

CLI usage:
  blender --background --factory-startup --python blender_pbr_bake_glb.py -- \
    --blend in.blend --out out.glb --ao-mode fast --verify-png verify.png
"""
import argparse
import json
import os
import struct
import sys
import time
import bpy
import bmesh
import numpy as np
from mathutils import Vector

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
import blender_hip_render_kit as kit


SKIP_AO_TOKENS = ("bolt", "washer", "nut", "screw", "rivet", "pin", "glass", "lens", "led", "core", "eye", "ember")


def get_best_vcolor_mode():
    rna = bpy.ops.export_scene.gltf.get_rna_type()
    prop = rna.properties.get("export_vertex_color")
    if prop is None:
        return None
    items = [i.identifier for i in prop.enum_items]
    for cand in ("MATERIAL", "ACTIVE", "ALL"):
        if cand in items:
            return cand
    return None


def sample_socket_color(sock, default=(0.5, 0.5, 0.5, 1.0)):
    """Extract representative RGBA from an unlinked socket or simple Mix/Image downstream node."""
    if sock is None:
        return default
    if not sock.is_linked:
        dv = sock.default_value
        if isinstance(dv, (int, float)):
            return (float(dv), float(dv), float(dv), 1.0)
        return tuple(float(v) for v in dv)
    node = sock.links[0].from_node
    if node.type == "MIX" and node.data_type == "RGBA":
        return sample_socket_color(node.inputs[7], sample_socket_color(node.inputs[6], default))
    if node.type == "VALTORGB" and len(node.color_ramp.elements) > 0:
        els = node.color_ramp.elements
        return tuple(float(v) for v in els[len(els) // 2].color)
    return default


def sample_socket_float(sock, default=0.5):
    if sock is None:
        return default
    if not sock.is_linked:
        return float(sock.default_value)
    node = sock.links[0].from_node
    if node.type == "MAP_RANGE":
        return 0.5 * (float(node.inputs[3].default_value) + float(node.inputs[4].default_value))
    if node.type == "MIX" and node.data_type == "FLOAT":
        return 0.5 * (float(node.inputs[2].default_value) + float(node.inputs[3].default_value))
    return default


def sync_viewport_colors(mats):
    for m in mats:
        if not m or not m.use_nodes:
            continue
        bsdf = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if not bsdf:
            continue
        bc = bsdf.inputs["Base Color"]
        if not bc.is_linked:
            m.diffuse_color = tuple(bc.default_value)
        elif tuple(m.diffuse_color[:3]) == (0.8, 0.8, 0.8):
            m.diffuse_color = sample_socket_color(bc, (0.35, 0.35, 0.38, 1.0))
        m.metallic = sample_socket_float(bsdf.inputs["Metallic"], m.metallic)
        m.roughness = sample_socket_float(bsdf.inputs["Roughness"], m.roughness)


def _prepare_unique_meshes_and_uvs(objs):
    """Make multi-user mesh data single-user and normalize active UV layer name to 'UVMap'."""
    for o in objs:
        if o is None or o.type != "MESH" or o.data is None or len(o.data.polygons) == 0:
            continue
        if o.data.users > 1:
            o.data = o.data.copy()
        uvs = o.data.uv_layers
        if len(uvs) > 0:
            act = uvs.active or uvs[0]
            if act.name != "UVMap":
                existing = uvs.get("UVMap")
                if existing is not None and existing != act:
                    existing.name = "UVMap_alt"
                act.name = "UVMap"
            uvs.active = act


def ensure_box_uvs(obj, tile=3.0):
    me = obj.data
    if me is None or len(me.polygons) == 0:
        return False
    if len(me.uv_layers) > 0:
        return False
    bm = bmesh.new()
    bm.from_mesh(me)
    uv_layer = bm.loops.layers.uv.new("UVMap")
    mw = obj.matrix_world
    nrm_m = mw.to_3x3()
    for f in bm.faces:
        wn = nrm_m @ f.normal
        ax, ay, az = abs(wn.x), abs(wn.y), abs(wn.z)
        for loop in f.loops:
            wp = mw @ loop.vert.co
            if az >= ax and az >= ay:
                loop[uv_layer].uv = (wp.x * tile, wp.y * tile)
            elif ax >= ay:
                loop[uv_layer].uv = (wp.y * tile, wp.z * tile)
            else:
                loop[uv_layer].uv = (wp.x * tile, wp.z * tile)
    bm.to_mesh(me); bm.free(); me.update()
    return True


def _find_upstream_tex_image(sock, max_depth: int = 4):
    """Recursively recover underlying TEX_IMAGE socket even after Cycles AO/roughness realism pass."""
    if sock is None or not sock.is_linked or max_depth <= 0:
        return None
    node = sock.links[0].from_node
    if node.type == "TEX_IMAGE" and node.image is not None:
        return sock.links[0].from_socket
    if node.type == "MIX" and node.data_type == "RGBA":
        return _find_upstream_tex_image(node.inputs[6], max_depth - 1) or _find_upstream_tex_image(node.inputs[7], max_depth - 1)
    if node.type in ("MATH", "MAP_RANGE", "HUE_SAT", "BRIGHTCONTRAST"):
        for inp in node.inputs:
            hit = _find_upstream_tex_image(inp, max_depth - 1)
            if hit is not None:
                return hit
    return None


def make_gltf_safe_direct(mat, multiply_vcolor=False):
    """Ensure Principled BSDF exports crisp glTF PBR textures + factors without destroying tiled maps."""
    if not mat or not mat.use_nodes:
        return
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if not bsdf:
        return
    bc = bsdf.inputs["Base Color"]
    tex_bc = _find_upstream_tex_image(bc)
    base_rgba = tuple(bc.default_value) if not bc.is_linked else sample_socket_color(bc, tuple(mat.diffuse_color))
    if tex_bc is not None:
        if not (bc.is_linked and bc.links[0].from_socket == tex_bc):
            for l in list(bc.links):
                nt.links.remove(l)
            nt.links.new(tex_bc, bc)
        direct_tex = True
    else:
        for l in list(bc.links):
            nt.links.remove(l)
        bc.default_value = base_rgba
        direct_tex = False

    met_in = bsdf.inputs["Metallic"]
    if met_in.is_linked:
        tex_m = _find_upstream_tex_image(met_in)
        if tex_m is not None:
            if met_in.links[0].from_socket != tex_m:
                for l in list(met_in.links):
                    nt.links.remove(l)
                nt.links.new(tex_m, met_in)
        else:
            val = sample_socket_float(met_in, mat.metallic)
            for l in list(met_in.links):
                nt.links.remove(l)
            met_in.default_value = val

    rgh_in = bsdf.inputs["Roughness"]
    if rgh_in.is_linked:
        tex_r = _find_upstream_tex_image(rgh_in)
        if tex_r is not None:
            if rgh_in.links[0].from_socket != tex_r:
                for l in list(rgh_in.links):
                    nt.links.remove(l)
                nt.links.new(tex_r, rgh_in)
        else:
            val = sample_socket_float(rgh_in, mat.roughness)
            for l in list(rgh_in.links):
                nt.links.remove(l)
            rgh_in.default_value = val

    tw = bsdf.inputs.get("Transmission Weight")
    if tw is not None and tw.is_linked and tw.links[0].from_node.type != "TEX_IMAGE":
        val = sample_socket_float(tw, 0.0)
        for l in list(tw.links):
            nt.links.remove(l)
        tw.default_value = val

    # Preserve glTF-native TEX_IMAGE -> NORMAL_MAP chains (strip Cycles-only Bevel/Bump)
    nrm = bsdf.inputs["Normal"]
    if nrm.is_linked:
        src = nrm.links[0].from_node
        keep = (src.type == "NORMAL_MAP" and src.inputs["Color"].is_linked and src.inputs["Color"].links[0].from_node.type == "TEX_IMAGE")
        if not keep:
            for l in list(nrm.links):
                nt.links.remove(l)

    if multiply_vcolor and not direct_tex:
        vc = nt.nodes.new("ShaderNodeVertexColor")
        vc.layer_name = "AO_Shade"
        mx = nt.nodes.new("ShaderNodeMix")
        mx.data_type = "RGBA"
        mx.blend_type = "MULTIPLY"
        mx.inputs[0].default_value = 1.0
        mx.inputs[6].default_value = base_rgba
        nt.links.new(vc.outputs["Color"], mx.inputs[7])
        nt.links.new(mx.outputs[2], bc)


def bake_selective_vertex_ao(scene, objs, samples=4, ao_domain="CORNER"):
    _prepare_unique_meshes_and_uvs(objs)
    hero_objs = []
    for o in objs:
        if o is None or o.type != "MESH" or o.data is None or len(o.data.polygons) == 0:
            continue
        nm = o.name.lower()
        if any(tok in nm for tok in SKIP_AO_TOKENS):
            continue
        mn, mx = kit.compute_world_bbox([o])
        if (mx - mn).length < 0.012:
            continue
        hero_objs.append(o)
    if not hero_objs:
        return []

    domain = "POINT" if str(ao_domain).upper() == "POINT" else "CORNER"
    if domain == "CORNER" and sum(len(o.data.loops) for o in hero_objs) > 1_500_000:
        domain = "POINT"
    if sum(len(o.data.vertices) for o in hero_objs) > 1_500_000:
        print("AO_SKIP_HIGH_POLY: exceeds safe memory bound")
        return []

    for o in hero_objs:
        me = o.data
        old = me.color_attributes.get("AO_Shade")
        if old:
            me.color_attributes.remove(old)
        ca = me.color_attributes.new(name="AO_Shade", type="BYTE_COLOR", domain=domain)
        me.color_attributes.active_color = ca
        idx = me.color_attributes.find("AO_Shade")
        if idx >= 0:
            me.color_attributes.render_color_index = idx

    prev_samples = scene.cycles.samples
    prev_denoise = scene.cycles.use_denoising
    prev_target = scene.render.bake.target
    prev_s2a = scene.render.bake.use_selected_to_active
    try:
        scene.cycles.samples = int(samples)
        scene.cycles.use_denoising = False
        scene.render.bake.target = "VERTEX_COLORS"
        scene.render.bake.use_selected_to_active = False
        bpy.ops.object.select_all(action="DESELECT")
        for o in hero_objs:
            o.select_set(True)
        bpy.context.view_layer.objects.active = hero_objs[0]
        bpy.ops.object.bake(type="AO")
    finally:
        scene.cycles.samples = prev_samples
        scene.cycles.use_denoising = prev_denoise
        scene.render.bake.target = prev_target
        scene.render.bake.use_selected_to_active = prev_s2a

    for o in hero_objs:
        ca = o.data.color_attributes.get("AO_Shade")
        if ca and len(ca.data) > 0:
            buf = np.empty(len(ca.data) * 4, dtype=np.float32)
            ca.data.foreach_get("color", buf)
            rgba = buf.reshape(-1, 4)
            rgba[:, :3] = 0.45 + 0.55 * rgba[:, :3]
            rgba[:, 3] = 1.0
            ca.data.foreach_set("color", buf)
        o.data.update()
    return hero_objs


def _bake_emit_channel(scene, obj, out_path, res, colorspace, channel_fn, samples=4, margin=8):
    img = bpy.data.images.new(f"__atlas_{os.path.basename(out_path)}", width=res, height=res, alpha=False)
    img.colorspace_settings.name = colorspace
    backups = []
    for slot in obj.material_slots:
        m = slot.material
        if not m or not m.use_nodes:
            continue
        nt = m.node_tree
        bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
        out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None) or next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
        if not bsdf or not out:
            continue
        orig = out.inputs["Surface"].links[0].from_socket if out.inputs["Surface"].is_linked else None
        em = nt.nodes.new("ShaderNodeEmission")
        em.inputs["Strength"].default_value = 1.0
        extra_nodes = channel_fn(nt, bsdf, em) or []
        nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
        tx = nt.nodes.new("ShaderNodeTexImage")
        tx.image = img
        for n in nt.nodes:
            n.select = False
        tx.select = True
        nt.nodes.active = tx
        backups.append((nt, out, orig, em, tx, extra_nodes))

    prev_samples = scene.cycles.samples
    prev_denoise = scene.cycles.use_denoising
    prev_bounces = scene.cycles.max_bounces
    prev_target = scene.render.bake.target
    prev_s2a = scene.render.bake.use_selected_to_active
    prev_clear = scene.render.bake.use_clear
    prev_margin = scene.render.bake.margin
    try:
        scene.cycles.samples = samples
        scene.cycles.use_denoising = False
        scene.cycles.max_bounces = 1
        scene.render.bake.target = "IMAGE_TEXTURES"
        scene.render.bake.use_selected_to_active = False
        scene.render.bake.use_clear = True
        scene.render.bake.margin = margin
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.bake(type="EMIT")

        img.filepath_raw = out_path
        img.file_format = "PNG"
        img.save()
    finally:
        scene.cycles.samples = prev_samples
        scene.cycles.use_denoising = prev_denoise
        scene.cycles.max_bounces = prev_bounces
        scene.render.bake.target = prev_target
        scene.render.bake.use_selected_to_active = prev_s2a
        scene.render.bake.use_clear = prev_clear
        scene.render.bake.margin = prev_margin
        for nt, out, orig, em, tx, extra_nodes in backups:
            if orig is not None:
                nt.links.new(orig, out.inputs["Surface"])
            for en in extra_nodes:
                nt.nodes.remove(en)
            nt.nodes.remove(em)
            nt.nodes.remove(tx)
        bpy.data.images.remove(img)


def bake_joined_atlas(scene, objs, atlas_dir, res=2048, samples=4):
    """Track 4 optimized S2: Smart UV Pack -> JOIN into single mesh -> bake once (no Nx overhead!)."""
    os.makedirs(atlas_dir, exist_ok=True)
    non_empty = [o for o in objs if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0]
    if not non_empty:
        return []
    _prepare_unique_meshes_and_uvs(non_empty)

    opaque_objs = []
    glass_objs = []
    for o in non_empty:
        has_trans = False
        for sl in o.material_slots:
            m = sl.material
            if m and m.use_nodes:
                bsdf = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
                if bsdf and "Transmission Weight" in bsdf.inputs and not bsdf.inputs["Transmission Weight"].is_linked and bsdf.inputs["Transmission Weight"].default_value > 0.2:
                    has_trans = True
        (glass_objs if has_trans else opaque_objs).append(o)

    for go in glass_objs:
        for sl in go.material_slots:
            if sl.material:
                make_gltf_safe_direct(sl.material, multiply_vcolor=False)

    if not opaque_objs:
        return glass_objs

    # Single combined UV unwrap + pack across all opaque objects
    bpy.ops.object.select_all(action="DESELECT")
    for o in opaque_objs:
        if len(o.data.uv_layers) == 0:
            o.data.uv_layers.new(name="UVMap")
        o.select_set(True)
    bpy.context.view_layer.objects.active = opaque_objs[0]
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.008)
    bpy.ops.uv.pack_islands(margin=0.006)
    bpy.ops.object.mode_set(mode="OBJECT")

    # JOIN before baking to eliminate N x BVH/dilation cycles!
    bpy.ops.object.select_all(action="DESELECT")
    for o in opaque_objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = opaque_objs[0]
    bpy.ops.object.join()
    joined = bpy.context.view_layer.objects.active
    joined.name = "Baked_Atlas_Mesh"
    joined.data.name = "Baked_Atlas_Mesh"

    # Compute max emission strength, normal links & uniform scalar metallic/roughness (skip redundant 2K solid bakes!)
    max_em = 0.0
    has_normal_links = False
    met_vals, rgh_vals = [], []
    met_linked = rgh_linked = False
    for sl in joined.material_slots:
        m = sl.material
        if m and m.use_nodes:
            bsdf = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if bsdf:
                if "Emission Strength" in bsdf.inputs:
                    es = bsdf.inputs["Emission Strength"]
                    val = sample_socket_float(es, 0.0) if es.is_linked else float(es.default_value)
                    max_em = max(max_em, val)
                nrm_in = bsdf.inputs.get("Normal")
                if nrm_in is not None and nrm_in.is_linked:
                    has_normal_links = True
                m_in = bsdf.inputs.get("Metallic")
                if m_in is not None:
                    if m_in.is_linked:
                        met_linked = True
                    else:
                        met_vals.append(round(float(m_in.default_value), 4))
                r_in = bsdf.inputs.get("Roughness")
                if r_in is not None:
                    if r_in.is_linked:
                        rgh_linked = True
                    else:
                        rgh_vals.append(round(float(r_in.default_value), 4))

    uniform_met = (not met_linked and len(set(met_vals)) == 1)
    uniform_rgh = (not rgh_linked and len(set(rgh_vals)) == 1)

    def wire_sock(sock_name, guard_emission=False):
        def _fn(nt, bsdf, em):
            extra = []
            if guard_emission:
                es = bsdf.inputs.get("Emission Strength")
                ec = bsdf.inputs.get("Emission Color")
                if es is None or max_em <= 0.0 or (not es.is_linked and es.default_value <= 0.0):
                    em.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
                    em.inputs["Strength"].default_value = 0.0
                    return extra
                if ec is not None and ec.is_linked:
                    nt.links.new(ec.links[0].from_socket, em.inputs["Color"])
                elif ec is not None:
                    em.inputs["Color"].default_value = tuple(ec.default_value)
                if not es.is_linked:
                    em.inputs["Strength"].default_value = max(0.0, min(1.0, float(es.default_value) / max_em))
                else:
                    div = nt.nodes.new("ShaderNodeMath")
                    div.operation = "DIVIDE"
                    div.use_clamp = True
                    nt.links.new(es.links[0].from_socket, div.inputs[0])
                    div.inputs[1].default_value = max_em
                    nt.links.new(div.outputs["Value"], em.inputs["Strength"])
                    extra.append(div)
                return extra
            sock = bsdf.inputs.get(sock_name)
            if sock is None:
                em.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
            elif sock.is_linked:
                nt.links.new(sock.links[0].from_socket, em.inputs["Color"])
            else:
                dv = sock.default_value
                em.inputs["Color"].default_value = (float(dv), float(dv), float(dv), 1.0) if isinstance(dv, (int, float)) else tuple(dv)
            return extra
        return _fn

    p_bc = os.path.join(atlas_dir, "atlas_basecolor.png")
    p_met = os.path.join(atlas_dir, "atlas_metallic.png")
    p_rgh = os.path.join(atlas_dir, "atlas_roughness.png")
    p_emi = os.path.join(atlas_dir, "atlas_emission.png")
    p_nrm = os.path.join(atlas_dir, "atlas_normal.png")

    _bake_emit_channel(scene, joined, p_bc, res, "sRGB", wire_sock("Base Color"), samples=samples)
    if not uniform_met:
        _bake_emit_channel(scene, joined, p_met, res, "Non-Color", wire_sock("Metallic"), samples=samples)
    if not uniform_rgh:
        _bake_emit_channel(scene, joined, p_rgh, res, "Non-Color", wire_sock("Roughness"), samples=samples)
    if max_em > 0.0:
        _bake_emit_channel(scene, joined, p_emi, res, "sRGB", wire_sock("Emission Color", guard_emission=True), samples=samples)

    if has_normal_links:
        # Tangent-space normal bake across joined mesh (only when source materials actually link Normal)
        img_n = bpy.data.images.new("__atlas_nrm", width=res, height=res, alpha=False)
        img_n.colorspace_settings.name = "Non-Color"
        n_tx = []
        for sl in joined.material_slots:
            m = sl.material
            if not m or not m.use_nodes:
                continue
            nt = m.node_tree
            tx = nt.nodes.new("ShaderNodeTexImage")
            tx.image = img_n
            for n in nt.nodes:
                n.select = False
            tx.select = True
            nt.nodes.active = tx
            n_tx.append((nt, tx))
        prev_samples = scene.cycles.samples
        prev_denoise = scene.cycles.use_denoising
        prev_target = scene.render.bake.target
        prev_s2a = scene.render.bake.use_selected_to_active
        prev_nspace = scene.render.bake.normal_space
        prev_clear = scene.render.bake.use_clear
        prev_margin = scene.render.bake.margin
        try:
            scene.cycles.samples = samples
            scene.cycles.use_denoising = False
            scene.render.bake.target = "IMAGE_TEXTURES"
            scene.render.bake.use_selected_to_active = False
            scene.render.bake.normal_space = "TANGENT"
            scene.render.bake.use_clear = True
            scene.render.bake.margin = 8
            bpy.ops.object.select_all(action="DESELECT")
            joined.select_set(True)
            bpy.context.view_layer.objects.active = joined
            bpy.ops.object.bake(type="NORMAL")
            img_n.filepath_raw = p_nrm
            img_n.file_format = "PNG"
            img_n.save()
        finally:
            scene.cycles.samples = prev_samples
            scene.cycles.use_denoising = prev_denoise
            scene.render.bake.target = prev_target
            scene.render.bake.use_selected_to_active = prev_s2a
            scene.render.bake.normal_space = prev_nspace
            scene.render.bake.use_clear = prev_clear
            scene.render.bake.margin = prev_margin
            for nt, tx in n_tx:
                nt.nodes.remove(tx)
            bpy.data.images.remove(img_n)

    mat_atlas = bpy.data.materials.new("Mat_Baked_Atlas")
    if getattr(mat_atlas, "node_tree", None) is None:
        mat_atlas.use_nodes = True
    nt = mat_atlas.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs[0], out.inputs[0])

    def add_img(path, cs):
        tx = nt.nodes.new("ShaderNodeTexImage")
        im = bpy.data.images.load(path, check_existing=True)
        im.colorspace_settings.name = cs
        tx.image = im
        return tx

    nt.links.new(add_img(p_bc, "sRGB").outputs["Color"], bsdf.inputs["Base Color"])
    if uniform_met:
        bsdf.inputs["Metallic"].default_value = met_vals[0]
    else:
        nt.links.new(add_img(p_met, "Non-Color").outputs["Color"], bsdf.inputs["Metallic"])
    if uniform_rgh:
        bsdf.inputs["Roughness"].default_value = rgh_vals[0]
    else:
        nt.links.new(add_img(p_rgh, "Non-Color").outputs["Color"], bsdf.inputs["Roughness"])
    if has_normal_links:
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nt.links.new(add_img(p_nrm, "Non-Color").outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
    if max_em > 0.0:
        nt.links.new(add_img(p_emi, "sRGB").outputs["Color"], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = max_em

    joined.data.materials.clear()
    joined.data.materials.append(mat_atlas)
    return [joined] + glass_objs


def assert_glb_colors(path):
    with open(path, "rb") as f:
        f.read(12)
        clen, _ = struct.unpack("<II", f.read(8))
        j = json.loads(f.read(clen))
    mats = j.get("materials", [])
    imgs = j.get("images", [])
    prims, cols = 0, 0
    for mesh in j.get("meshes", []):
        for p in mesh.get("primitives", []):
            prims += 1
            if "COLOR_0" in p.get("attributes", {}):
                cols += 1
    missing = []
    for m in mats:
        pbr = m.get("pbrMetallicRoughness", {})
        if pbr.get("baseColorFactor") is None and "baseColorTexture" not in pbr:
            missing.append(m.get("name", "?"))
    print(f"GLB_CHECK {os.path.basename(path)} ({os.path.getsize(path)/1024/1024:.2f} MB) mats={len(mats)} imgs={len(imgs)} COLOR_0={cols}/{prims} missing={missing}")
    if missing:
        raise RuntimeError(f"GLB missing baseColorFactor/baseColorTexture: {missing}")


def parse_cli():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--blend", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--collection", default=None)
    p.add_argument("--ao-mode", default="fast", choices=["off", "fast", "tiled", "full"])
    p.add_argument("--ao-domain", default="CORNER", choices=["CORNER", "POINT"])
    p.add_argument("--atlas-res", type=int, default=2048)
    p.add_argument("--fix-viewport", action="store_true")
    p.add_argument("--verify-png", default=None)
    return p.parse_args(argv)


def main():
    t0 = time.time()
    args = parse_cli()
    bpy.ops.wm.open_mainfile(filepath=args.blend)
    scene = bpy.context.scene
    kit.enable_gpu(scene)

    if args.collection:
        col = bpy.data.collections.get(args.collection)
        if not col:
            raise RuntimeError(f"Collection not found: {args.collection}")
        objs = [o for o in col.objects if o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0]
    else:
        objs = [o for o in bpy.data.objects if o.type == "MESH" and not kit.is_backdrop_mesh(o) and o.data is not None and len(o.data.polygons) > 0]

    _prepare_unique_meshes_and_uvs(objs)
    mats = {sl.material for o in objs for sl in o.material_slots if sl.material}
    sync_viewport_colors(mats)
    if args.fix_viewport:
        kit.set_viewport_material_preview()
        bpy.ops.wm.save_as_mainfile(filepath=args.blend)
        print("FIXED_VIEWPORT:", args.blend)

    # Apply modifiers on all target meshes in memory before UV/AO/export
    for o in objs:
        if len(o.modifiers) > 0:
            bpy.ops.object.select_all(action="DESELECT")
            o.select_set(True)
            bpy.context.view_layer.objects.active = o
            bpy.ops.object.convert(target="MESH")
        ensure_box_uvs(o, tile=3.0)

    if args.ao_mode == "full":
        atlas_dir = os.path.splitext(args.out)[0] + "_atlas"
        export_objs = bake_joined_atlas(scene, objs, atlas_dir, res=args.atlas_res, samples=4)
        vc_mode = None
    elif args.ao_mode in ("fast", "tiled"):
        if args.ao_mode == "tiled":
            for m in mats:
                make_gltf_safe_direct(m, multiply_vcolor=False)
            export_objs = objs
            vc_mode = None
        else:
            hero_ao_objs = bake_selective_vertex_ao(scene, objs, samples=4, ao_domain=args.ao_domain)
            hero_ao_mats = {sl.material for o in hero_ao_objs for sl in o.material_slots if sl.material}
            for m in mats:
                make_gltf_safe_direct(m, multiply_vcolor=(m in hero_ao_mats))
            export_objs = objs
            vc_mode = get_best_vcolor_mode()
    else:
        for m in mats:
            make_gltf_safe_direct(m, multiply_vcolor=False)
        export_objs = objs
        vc_mode = None

    bpy.ops.object.select_all(action="DESELECT")
    for o in export_objs:
        o.select_set(True)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    kw = dict(
        filepath=args.out,
        use_selection=True,
        export_format="GLB",
        export_apply=True,
        export_yup=True,
        export_texcoords=True,
        export_normals=True,
        export_materials="EXPORT",
        export_image_format="AUTO",
    )
    if vc_mode is not None:
        kw["export_vertex_color"] = vc_mode
    bpy.ops.export_scene.gltf(**kw)
    assert_glb_colors(args.out)
    print(f"EXPORT_TOTAL_SEC={time.time() - t0:.2f} mode={args.ao_mode}")

    if args.verify_png:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=args.out)
        s = bpy.context.scene
        kit.enable_gpu(s)
        imp_objs = [o for o in bpy.data.objects if o.type == "MESH"]
        exp = kit.apply_lighting_preset(s, imp_objs, "studio_cyclorama", add_backdrop=True)
        kit.setup_agx_oidn(s, samples=24, exposure=exp)
        kit.auto_frame_camera(s, imp_objs, azimuth_deg=28.0, elevation_deg=18.0, lens_mm=55.0, margin=1.24, res_x=640, res_y=480)
        os.makedirs(os.path.dirname(os.path.abspath(args.verify_png)), exist_ok=True)
        s.render.filepath = args.verify_png
        bpy.ops.render.render(write_still=True)
        print("VERIFY_PNG_DONE:", args.verify_png)


if __name__ == "__main__":
    main()
