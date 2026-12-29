# -*- coding: utf-8 -*-
"""Reusable generic Blender geometry & staging helpers (blender_geom_kit.py).

Scope:
  Generic mesh/UV/curve utilities and simple display plinths for LookDev & assembly.
  Hard-surface CAD geometry should come from unified-cad / build123d, and sculptural
  or organic reliefs should come from external base meshes — never hand-coded here.

Provided helpers:
  - ensure_collection / _link_obj
  - assign_box_uvs
  - finalize_mesh           (outward normals, edge-angle creases, material-seam preservation)
  - sample_polyline_smooth  (Catmull-Rom curve subdivision)
  - make_tube_loft          (parallel-transport twist-free loft along 3D curve)
  - make_revolve_x          (lathe profile revolve along X axis with cylindrical UVs)
  - make_showcase_stand     (chamfered display plinth + optional inlay + twin cradles)
"""
from __future__ import annotations

import math
import bpy
import bmesh
from mathutils import Matrix, Vector


def ensure_collection(name: str, scene=None):
    scene = scene or bpy.context.scene
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
        scene.collection.children.link(col)
    return col


def _link_obj(obj, col=None):
    if col is not None:
        if obj.name not in col.objects:
            col.objects.link(obj)
    elif obj.name not in bpy.context.scene.collection.objects:
        bpy.context.scene.collection.objects.link(obj)
    return obj


def assign_box_uvs(obj, tile_m: float = 0.25):
    """Assign physical-meter triplanar box UVs so seamless PBR maps never stretch."""
    me = obj.data
    if me is None or len(me.polygons) == 0:
        return
    bm = bmesh.new()
    bm.from_mesh(me)
    uv_layer = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    inv = 1.0 / max(1e-4, float(tile_m))
    mw = obj.matrix_world
    nrm_m = mw.to_3x3()
    for f in bm.faces:
        wn = nrm_m @ f.normal
        ax, ay, az = abs(wn.x), abs(wn.y), abs(wn.z)
        for loop in f.loops:
            wp = mw @ loop.vert.co
            if az >= ax and az >= ay:
                loop[uv_layer].uv = (wp.x * inv, wp.y * inv)
            elif ax >= ay:
                loop[uv_layer].uv = (wp.y * inv, wp.z * inv)
            else:
                loop[uv_layer].uv = (wp.x * inv, wp.z * inv)
    bm.to_mesh(me)
    bm.free()
    me.update()


def finalize_mesh(obj, sharp_deg: float = 34.0, uv_tile_m: float | None = 0.22):
    """Recalc outward normals, apply crisp edge-angle smooth/sharp creases, and UVs."""
    me = obj.data
    if me is None or len(me.polygons) == 0:
        return obj
    if "custom_normal" in me.attributes:
        me.attributes.remove(me.attributes["custom_normal"])
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    thr = math.radians(sharp_deg)
    for f in bm.faces:
        f.smooth = True
    for e in bm.edges:
        if len(e.link_faces) == 2:
            diff_mat = (e.link_faces[0].material_index != e.link_faces[1].material_index)
            e.smooth = (not diff_mat) and (e.calc_face_angle(0.0) <= thr)
        else:
            e.smooth = False
    bm.to_mesh(me)
    bm.free()
    me.update()
    if uv_tile_m is not None:
        assign_box_uvs(obj, tile_m=uv_tile_m)
    return obj


def _set_mats(obj, mats):
    obj.data.materials.clear()
    for m in mats:
        if m is not None:
            obj.data.materials.append(m)


def _catmull_point(p0: Vector, p1: Vector, p2: Vector, p3: Vector, t: float) -> Vector:
    t2 = t * t
    t3 = t2 * t
    return 0.5 * (
        (2.0 * p1)
        + (-p0 + p2) * t
        + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * t2
        + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * t3
    )


def sample_polyline_smooth(pts: list[tuple[float, float, float]], subdivisions: int = 8) -> list[Vector]:
    vs = [Vector(p) for p in pts]
    if len(vs) < 2:
        return vs
    ext = [vs[0] + (vs[0] - vs[1])] + vs + [vs[-1] + (vs[-1] - vs[-2])]
    out: list[Vector] = []
    for i in range(len(vs) - 1):
        for s in range(subdivisions):
            out.append(_catmull_point(ext[i], ext[i + 1], ext[i + 2], ext[i + 3], s / subdivisions))
    out.append(vs[-1])
    return out


def make_tube_loft(
    name: str,
    centers: list[Vector],
    radii: list[float],
    mat,
    segs: int = 16,
    cap_start: bool = True,
    cap_end: bool = True,
    scale_yz: list[tuple[float, float]] | None = None,
    col=None,
    uv_tile_m: float = 0.16,
):
    """Smooth parallel-transport frame loft along a 3D curve (zero twist)."""
    n = len(centers)
    bm = bmesh.new()
    rings = []
    prev_n = None
    for i in range(n):
        if i == 0:
            t = (centers[1] - centers[0]).normalized()
        elif i == n - 1:
            t = (centers[-1] - centers[-2]).normalized()
        else:
            t = (centers[i + 1] - centers[i - 1]).normalized()
        if t.length < 1e-6:
            t = Vector((1, 0, 0))
        if prev_n is None:
            ref = Vector((0, 0, 1)) if abs(t.z) < 0.85 else Vector((0, 1, 0))
            norm = (ref - t * ref.dot(t)).normalized()
        else:
            norm = prev_n - t * prev_n.dot(t)
            if norm.length < 1e-5:
                ref = Vector((0, 1, 0)) if abs(t.y) < 0.85 else Vector((0, 0, 1))
                norm = (ref - t * ref.dot(t)).normalized()
            else:
                norm.normalize()
        binorm = t.cross(norm).normalized()
        prev_n = norm
        sy, sz = scale_yz[i] if scale_yz is not None else (1.0, 1.0)
        r = max(0.00015, float(radii[i]))
        ring = []
        for s in range(segs):
            ang = 2.0 * math.pi * s / segs
            p = centers[i] + binorm * (math.cos(ang) * r * sy) + norm * (math.sin(ang) * r * sz)
            ring.append(bm.verts.new(p))
        rings.append(ring)

    for i in range(n - 1):
        r0, r1 = rings[i], rings[i + 1]
        for s in range(segs):
            sn = (s + 1) % segs
            f = bm.faces.new((r0[s], r0[sn], r1[sn], r1[s]))
            f.smooth = True
    if cap_start:
        f = bm.faces.new(list(reversed(rings[0])))
        f.smooth = False
    if cap_end:
        f = bm.faces.new(rings[-1])
        f.smooth = False

    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    _link_obj(obj, col)
    _set_mats(obj, [mat])
    return finalize_mesh(obj, sharp_deg=45.0, uv_tile_m=uv_tile_m)


def make_revolve_x(
    name: str,
    profile_xr: list[tuple[float, float]],
    mat,
    segs: int = 40,
    axis_fn=None,
    col=None,
    sharp_deg: float = 36.0,
    uv_tile_m: float = 0.20,
    cap_start: bool = True,
    cap_end: bool = True,
):
    """Revolve (x, radius) profile around X axis (or curved center y,z via axis_fn(x))."""
    bm = bmesh.new()
    rings = []
    for x, r in profile_xr:
        cy, cz = axis_fn(x) if axis_fn else (0.0, 0.0)
        rr = max(0.0001, float(r))
        ring = []
        for s in range(segs):
            ang = 2.0 * math.pi * s / segs
            ring.append(bm.verts.new((float(x), cy + rr * math.cos(ang), cz + rr * math.sin(ang))))
        rings.append(ring)
    for i in range(len(rings) - 1):
        r0, r1 = rings[i], rings[i + 1]
        for s in range(segs):
            sn = (s + 1) % segs
            f = bm.faces.new((r0[s], r1[s], r1[sn], r0[sn]))
            f.smooth = True
    if cap_start:
        bm.faces.new(list(reversed(rings[0]))).smooth = False
    if cap_end:
        bm.faces.new(rings[-1]).smooth = False

    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    _link_obj(obj, col)
    _set_mats(obj, [mat])
    finalize_mesh(obj, sharp_deg=sharp_deg, uv_tile_m=None)
    bm2 = bmesh.new()
    bm2.from_mesh(me)
    uv_layer = bm2.loops.layers.uv.new("UVMap")
    inv = 1.0 / max(1e-4, uv_tile_m)
    x0 = profile_xr[0][0]
    for f in bm2.faces:
        for lp in f.loops:
            co = lp.vert.co
            cy, cz = axis_fn(co.x) if axis_fn else (0.0, 0.0)
            ang = math.atan2(co.z - cz, co.y - cy) / (2.0 * math.pi) + 0.5
            lp[uv_layer].uv = (ang * 0.65, (co.x - x0) * inv)
    bm2.to_mesh(me)
    bm2.free()
    me.update()
    return obj


def make_showcase_stand(
    name: str,
    x_posts: tuple[float, float],
    axis_fn,
    shaft_r: float,
    mat_plinth,
    mat_inlay,
    mat_pillar,
    col=None,
):
    """Beveled display plinth + recessed inlay border + twin pillars with seated cradles."""
    objs = []
    px0, px1 = min(x_posts), max(x_posts)
    cx = 0.5 * (px0 + px1)
    span_x = (px1 - px0) + 0.34
    base_y = 0.22
    base_h = 0.036
    z0 = 0.0

    bm = bmesh.new()
    bmesh.ops.create_cube(
        bm,
        size=1.0,
        matrix=Matrix.Translation((cx, 0.0, z0 + base_h * 0.5)) @ Matrix.Diagonal((span_x, base_y, base_h, 1.0)),
    )
    bmesh.ops.bevel(bm, geom=list(bm.edges), offset=0.006, segments=3, affect="EDGES", clamp_overlap=True)
    me = bpy.data.meshes.new(f"{name}_Plinth")
    bm.to_mesh(me)
    bm.free()
    plinth = bpy.data.objects.new(f"{name}_Plinth", me)
    _link_obj(plinth, col)
    _set_mats(plinth, [mat_plinth])
    finalize_mesh(plinth, sharp_deg=38.0, uv_tile_m=0.38)
    objs.append(plinth)

    iw = span_x - 0.056
    id_y = base_y - 0.056
    th = 0.006
    iz = z0 + base_h + 0.0012
    bm_in = bmesh.new()
    for sx, sy, ox, oy in (
        (iw, th, cx, id_y * 0.5),
        (iw, th, cx, -id_y * 0.5),
        (th, id_y, cx - iw * 0.5, 0.0),
        (th, id_y, cx + iw * 0.5, 0.0),
    ):
        bmesh.ops.create_cube(
            bm_in,
            size=1.0,
            matrix=Matrix.Translation((ox, oy, iz)) @ Matrix.Diagonal((sx, sy, 0.0028, 1.0)),
        )
    me_in = bpy.data.meshes.new(f"{name}_Inlay")
    bm_in.to_mesh(me_in)
    bm_in.free()
    inlay = bpy.data.objects.new(f"{name}_Inlay", me_in)
    _link_obj(inlay, col)
    _set_mats(inlay, [mat_inlay])
    finalize_mesh(inlay, sharp_deg=30.0, uv_tile_m=0.14)
    objs.append(inlay)

    for idx, xp in enumerate(x_posts):
        cy, cz = axis_fn(xp)
        seat_z = cz - shaft_r - 0.002
        post_h = max(0.04, seat_z - base_h)
        bm_p = bmesh.new()
        bmesh.ops.create_cube(
            bm_p,
            size=1.0,
            matrix=Matrix.Translation((xp, cy, base_h + 0.008)) @ Matrix.Diagonal((0.052, 0.068, 0.016, 1.0)),
        )
        bmesh.ops.create_cube(
            bm_p,
            size=1.0,
            matrix=Matrix.Translation((xp, cy, base_h + post_h * 0.5)) @ Matrix.Diagonal((0.022, 0.032, post_h, 1.0)),
        )
        bmesh.ops.bevel(bm_p, geom=list(bm_p.edges), offset=0.0022, segments=2, affect="EDGES", clamp_overlap=True)
        me_p = bpy.data.meshes.new(f"{name}_Post_{idx}")
        bm_p.to_mesh(me_p)
        bm_p.free()
        post_o = bpy.data.objects.new(f"{name}_Post_{idx}", me_p)
        _link_obj(post_o, col)
        _set_mats(post_o, [mat_pillar])
        finalize_mesh(post_o, sharp_deg=36.0, uv_tile_m=0.18)
        objs.append(post_o)

        bm_u = bmesh.new()
        u_pts = []
        r_cr = shaft_r + 0.0032
        for k in range(11):
            ang = math.pi + math.pi * (k / 10.0)
            u_pts.append(Vector((xp, cy + r_cr * math.cos(ang), cz + r_cr * math.sin(ang))))
        u_pts_l = [Vector((p.x - 0.014, p.y, p.z)) for p in u_pts]
        u_pts_r = [Vector((p.x + 0.014, p.y, p.z)) for p in u_pts]
        v_in_l = [bm_u.verts.new(p) for p in u_pts_l]
        v_in_r = [bm_u.verts.new(p) for p in u_pts_r]
        v_out_l = [bm_u.verts.new(p + (p - Vector((xp - 0.014, cy, cz))).normalized() * 0.0045) for p in u_pts_l]
        v_out_r = [bm_u.verts.new(p + (p - Vector((xp + 0.014, cy, cz))).normalized() * 0.0045) for p in u_pts_r]
        for k in range(10):
            bm_u.faces.new((v_in_l[k], v_in_r[k], v_in_r[k + 1], v_in_l[k + 1])).smooth = True
            bm_u.faces.new((v_out_l[k + 1], v_out_r[k + 1], v_out_r[k], v_out_l[k])).smooth = True
            bm_u.faces.new((v_in_l[k], v_in_l[k + 1], v_out_l[k + 1], v_out_l[k])).smooth = False
            bm_u.faces.new((v_out_r[k], v_out_r[k + 1], v_in_r[k + 1], v_in_r[k])).smooth = False
        bm_u.faces.new((v_in_l[0], v_out_l[0], v_out_r[0], v_in_r[0])).smooth = False
        bm_u.faces.new((v_in_r[-1], v_out_r[-1], v_out_l[-1], v_in_l[-1])).smooth = False
        me_u = bpy.data.meshes.new(f"{name}_Cradle_{idx}")
        bm_u.to_mesh(me_u)
        bm_u.free()
        cradle = bpy.data.objects.new(f"{name}_Cradle_{idx}", me_u)
        _link_obj(cradle, col)
        _set_mats(cradle, [mat_inlay])
        finalize_mesh(cradle, sharp_deg=36.0, uv_tile_m=0.10)
        objs.append(cradle)

    return objs
