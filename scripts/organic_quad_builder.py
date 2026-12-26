# -*- coding: utf-8 -*-
"""Headless Open-Source Organic Creature/Character Blockout, Quad Remesher & MPFB2 Bridge.

Runs inside Blender 5.3 headless (--background --factory-startup --python ...).
Zero paid cloud APIs, zero CUDA dependency, 100% open-source & AI-callable.

Modes:
  creature    Build a clean, watertight, quad-remeshed organic creature/character
              base mesh from a built-in preset or JSON skeleton spec
              (Skin Modifier -> Subsurf -> Voxel Remesh -> Quadriflow).
  remesh      Convert any dirty high-poly triangle mesh (Sketchfab / AI Image-to-3D .glb)
              into a clean, watertight, sculptable quad mesh (Voxel + Quadriflow).
  mpfb_human  Generate a rigged, clean-quad human character via MPFB2 Blender Extension
              when installed (auto-resolves Blender 5.x extension module namespace).

CLI usage:
  blender --background --factory-startup --python-exit-code 1 --python organic_quad_builder.py -- \
    --mode creature --preset dragon_wyvern --out out/dragon.glb --target-faces 6000
  blender --background --factory-startup --python-exit-code 1 --python organic_quad_builder.py -- \
    --mode remesh --input raw.glb --out out/clean_quad.glb --voxel-size 0.015 --target-faces 8000
  blender --background --python-exit-code 1 --python organic_quad_builder.py -- \
    --mode mpfb_human --out out/hero.glb --rig rigify --params '{"gender":0.8,"height":0.7}'
"""
import argparse
import importlib
import json
import math
import os
import sys
import time

import bpy


CREATURE_PRESETS = {
    "humanoid_hero": {
        "voxel_size": 0.018,
        "target_faces": 5500,
        "mirror_x": True,
        "verts": [
            [0.0, 0.0, 0.92],   # 0 pelvis
            [0.0, 0.0, 1.18],   # 1 waist
            [0.0, 0.0, 1.44],   # 2 chest
            [0.0, 0.0, 1.60],   # 3 neck
            [0.0, 0.0, 1.76],   # 4 head
            [0.20, 0.0, 1.44],  # 5 shoulder R
            [0.44, 0.0, 1.32],  # 6 elbow R
            [0.64, 0.0, 1.18],  # 7 wrist R
            [0.11, 0.0, 0.88],  # 8 hip R
            [0.13, 0.0, 0.48],  # 9 knee R
            [0.14, 0.0, 0.06],  # 10 ankle R
            [0.14, -0.14, 0.04],# 11 toe R
        ],
        "edges": [[0,1],[1,2],[2,3],[3,4],[2,5],[5,6],[6,7],[0,8],[8,9],[9,10],[10,11]],
        "radii": [
            [0.12, 0.10], [0.10, 0.09], [0.14, 0.11], [0.055, 0.055], [0.105, 0.115],
            [0.085, 0.08], [0.062, 0.06], [0.042, 0.036], [0.09, 0.09], [0.065, 0.065],
            [0.048, 0.048], [0.045, 0.032],
        ],
        "root": 0,
    },
    "dragon_wyvern": {
        "voxel_size": 0.032,
        "target_faces": 7000,
        "mirror_x": True,
        "verts": [
            [0.0, 0.0, 0.90],    # 0 pelvis
            [0.0, -0.45, 1.05],  # 1 torso mid
            [0.0, -0.95, 1.25],  # 2 chest
            [0.0, -1.35, 1.65],  # 3 neck mid
            [0.0, -1.72, 1.90],  # 4 skull
            [0.0, -2.08, 1.84],  # 5 snout
            [0.14, -1.56, 2.22], # 6 horn R
            [0.0, 0.65, 0.72],   # 7 tail 1
            [0.0, 1.35, 0.48],   # 8 tail 2
            [0.0, 2.05, 0.36],   # 9 tail tip
            [0.26, -0.92, 1.32], # 10 wing shoulder R
            [0.85, -0.60, 1.88], # 11 wing elbow R
            [1.65, -0.10, 2.15], # 12 wing wrist R
            [2.35, 0.45, 1.60],  # 13 wing tip R
            [0.26, 0.02, 0.80],  # 14 hip R
            [0.32, 0.14, 0.42],  # 15 knee R
            [0.30, -0.02, 0.08], # 16 foot R
        ],
        "edges": [
            [0,1],[1,2],[2,3],[3,4],[4,5],[4,6],
            [0,7],[7,8],[8,9],
            [2,10],[10,11],[11,12],[12,13],
            [0,14],[14,15],[15,16],
        ],
        "radii": [
            [0.24, 0.24], [0.28, 0.26], [0.34, 0.32], [0.16, 0.18], [0.18, 0.15], [0.10, 0.08], [0.035, 0.035],
            [0.18, 0.18], [0.11, 0.11], [0.04, 0.04],
            [0.13, 0.12], [0.10, 0.07], [0.075, 0.045], [0.035, 0.02],
            [0.15, 0.15], [0.10, 0.10], [0.09, 0.06],
        ],
        "root": 0,
    },
    "quadruped_beast": {
        "voxel_size": 0.022,
        "target_faces": 5500,
        "mirror_x": True,
        "verts": [
            [0.0, 0.35, 0.78],   # 0 pelvis
            [0.0, -0.05, 0.82],  # 1 spine
            [0.0, -0.48, 0.86],  # 2 chest
            [0.0, -0.78, 1.04],  # 3 neck
            [0.0, -1.00, 1.08],  # 4 head
            [0.0, -1.22, 1.02],  # 5 snout
            [0.10, -0.98, 1.24], # 6 ear R
            [0.0, 0.78, 0.84],   # 7 tail 1
            [0.0, 1.12, 0.68],   # 8 tail tip
            [0.18, -0.46, 0.76], # 9 front shoulder R
            [0.19, -0.42, 0.40], # 10 front knee R
            [0.19, -0.46, 0.05], # 11 front paw R
            [0.19, 0.36, 0.72],  # 12 rear hip R
            [0.20, 0.46, 0.38],  # 13 rear hock R
            [0.19, 0.36, 0.05],  # 14 rear paw R
        ],
        "edges": [
            [0,1],[1,2],[2,3],[3,4],[4,5],[4,6],
            [0,7],[7,8],[2,9],[9,10],[10,11],[0,12],[12,13],[13,14],
        ],
        "radii": [
            [0.18, 0.18], [0.19, 0.21], [0.22, 0.23], [0.13, 0.14], [0.14, 0.13], [0.075, 0.065], [0.035, 0.028],
            [0.07, 0.07], [0.035, 0.035],
            [0.11, 0.11], [0.07, 0.07], [0.065, 0.05],
            [0.125, 0.13], [0.075, 0.075], [0.065, 0.05],
        ],
        "root": 0,
    },
    "chibi_base": {
        "voxel_size": 0.015,
        "target_faces": 4500,
        "mirror_x": True,
        "verts": [
            [0.0, 0.0, 0.36],
            [0.0, 0.0, 0.56],
            [0.0, 0.0, 0.80],
            [0.15, 0.0, 0.54],
            [0.28, 0.0, 0.44],
            [0.09, 0.0, 0.30],
            [0.10, 0.0, 0.06],
        ],
        "edges": [[0,1],[1,2],[1,3],[3,4],[0,5],[5,6]],
        "radii": [[0.14,0.12],[0.13,0.11],[0.22,0.20],[0.07,0.07],[0.055,0.055],[0.075,0.075],[0.06,0.055]],
        "root": 0,
    },
}


def _export_obj_or_glb(obj, out_path: str):
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    ext = os.path.splitext(out_path)[1].lower()
    if ext in (".glb", ".gltf"):
        bpy.ops.export_scene.gltf(
            filepath=out_path, use_selection=True, export_format="GLB",
            export_apply=True, export_yup=True, export_normals=True, export_materials="EXPORT",
        )
    elif ext == ".obj":
        bpy.ops.wm.obj_export(filepath=out_path, export_selected_objects=True, forward_axis="Y", up_axis="Z")
    elif ext == ".stl":
        bpy.ops.wm.stl_export(filepath=out_path, export_selected_objects=True)
    elif ext == ".blend":
        bpy.ops.wm.save_as_mainfile(filepath=out_path)
    else:
        raise ValueError(f"Unsupported output extension: {ext}")


def _assign_clay_mat(obj, hex_rgb=(0.66, 0.68, 0.74, 1.0)):
    m = bpy.data.materials.new("Organic_Base_Mat")
    if getattr(m, "node_tree", None) is None:
        m.use_nodes = True
    bsdf = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = hex_rgb
    bsdf.inputs["Roughness"].default_value = 0.58
    m.diffuse_color = hex_rgb
    obj.data.materials.clear()
    obj.data.materials.append(m)


def _voxel_and_quadriflow(obj, voxel_size: float, target_faces: int, use_mirror_sym: bool = True):
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    obj.data.remesh_voxel_size = max(0.002, float(voxel_size))
    obj.data.remesh_voxel_adaptivity = 0.0
    bpy.ops.object.voxel_remesh()
    remesh_method = "voxel"
    if target_faces and target_faces > 0:
        try:
            bpy.ops.object.quadriflow_remesh(
                use_mesh_symmetry=bool(use_mirror_sym),
                use_preserve_sharp=False,
                use_preserve_boundary=False,
                preserve_attributes=False,
                smooth_normals=True,
                mode="FACES",
                target_faces=int(target_faces),
                seed=0,
            )
            remesh_method = "voxel+quadriflow"
        except Exception as exc:
            print("QUADRIFLOW_FALLBACK_VOXEL:", exc)
    bpy.ops.object.shade_smooth()
    return remesh_method


def _ground_object(obj):
    bpy.context.view_layer.update()
    from mathutils import Vector
    min_z = min((obj.matrix_world @ Vector(c)).z for c in obj.bound_box)
    obj.location.z -= min_z
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)


def run_creature(args) -> dict:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if args.spec and os.path.exists(args.spec):
        spec = json.loads(open(args.spec, "r", encoding="utf-8").read())
        label = os.path.splitext(os.path.basename(args.spec))[0]
    else:
        spec = CREATURE_PRESETS[args.preset]
        label = args.preset

    me = bpy.data.meshes.new(f"{label}_skel")
    me.from_pydata([tuple(v) for v in spec["verts"]], [tuple(e) for e in spec["edges"]], [])
    me.update()
    obj = bpy.data.objects.new(label, me)
    bpy.context.scene.collection.objects.link(obj)

    if spec.get("mirror_x", True):
        mir = obj.modifiers.new("Mirror", "MIRROR")
        mir.use_axis[0] = True
        mir.use_clip = True
        mir.merge_threshold = 0.005

    skin = obj.modifiers.new("Skin", "SKIN")
    skin.use_smooth_shade = True
    sverts = obj.data.skin_vertices[0].data
    radii = spec["radii"]
    for i, sv in enumerate(sverts):
        rx, ry = radii[i] if i < len(radii) else (0.08, 0.08)
        sv.radius = (float(rx), float(ry))
    root_idx = int(spec.get("root", 0))
    if 0 <= root_idx < len(sverts):
        sverts[root_idx].use_root = True

    sub = obj.modifiers.new("Subsurf", "SUBSURF")
    sub.levels = 2
    sub.render_levels = 2

    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.convert(target="MESH")
    obj = bpy.context.view_layer.objects.active

    voxel_size = float(args.voxel_size if args.voxel_size > 0 else spec.get("voxel_size", 0.02))
    target_faces = int(args.target_faces if args.target_faces > 0 else spec.get("target_faces", 5500))

    # Optional solid wing membranes fused cleanly via Voxel Remesh (for winged dragons/creatures!)
    if label == "dragon_wyvern":
        for side in (-1.0, 1.0):
            wm = bpy.data.meshes.new(f"wing_mem_{side}")
            wverts = [
                (0.24 * side, -0.88, 1.30),
                (0.84 * side, -0.58, 1.85),
                (1.62 * side, -0.10, 2.12),
                (2.30 * side, 0.42, 1.60),
                (1.42 * side, 0.40, 1.18),
                (0.45 * side, 0.16, 0.96),
            ]
            wfaces = [(0, 1, 5), (1, 2, 4), (1, 4, 5), (2, 3, 4)]
            wm.from_pydata(wverts, [], wfaces)
            wm.update()
            wo = bpy.data.objects.new(f"wing_mem_{side}", wm)
            bpy.context.scene.collection.objects.link(wo)
            sol = wo.modifiers.new("Solidify", "SOLIDIFY")
            sol.thickness = 0.055
            sol.offset = 0.0
            bpy.ops.object.select_all(action="DESELECT")
            wo.select_set(True)
            bpy.context.view_layer.objects.active = wo
            bpy.ops.object.convert(target="MESH")
            obj.select_set(True)
            bpy.context.view_layer.objects.active = obj
            bpy.ops.object.join()

    method = _voxel_and_quadriflow(obj, voxel_size, target_faces, use_mirror_sym=spec.get("mirror_x", True))
    _ground_object(obj)
    _assign_clay_mat(obj)
    _export_obj_or_glb(obj, args.out)

    quads = sum(1 for p in obj.data.polygons if len(p.vertices) == 4)
    tris = sum(max(0, len(p.vertices) - 2) for p in obj.data.polygons)
    return {
        "ok": True,
        "mode": "creature",
        "preset": label,
        "remesh_method": method,
        "polygons": len(obj.data.polygons),
        "quad_ratio": round(quads / max(1, len(obj.data.polygons)), 3),
        "tris_equiv": tris,
        "dims_m": [round(float(x), 4) for x in obj.dimensions],
        "out": os.path.abspath(args.out),
    }


def run_remesh(args) -> dict:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    inp = os.path.abspath(args.input)
    ext = os.path.splitext(inp)[1].lower()
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=inp)
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=inp, forward_axis="Y", up_axis="Z")
    elif ext == ".stl":
        bpy.ops.wm.stl_import(filepath=inp)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=inp)
    else:
        raise ValueError(f"Unsupported input: {ext}")

    meshes = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.polygons) > 0]
    if not meshes:
        raise RuntimeError("No meshes loaded for remesh")
    bpy.ops.object.select_all(action="DESELECT")
    for o in meshes:
        o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy.ops.object.join()
    obj = bpy.context.view_layer.objects.active
    tris_in = sum(max(0, len(p.vertices) - 2) for p in obj.data.polygons)
    max_d = max(0.01, max(obj.dimensions))
    voxel = float(args.voxel_size if args.voxel_size > 0 else max_d / 90.0)
    target_faces = int(args.target_faces if args.target_faces > 0 else 8000)
    method = _voxel_and_quadriflow(obj, voxel, target_faces, use_mirror_sym=False)
    if not obj.data.materials:
        _assign_clay_mat(obj)
    _export_obj_or_glb(obj, args.out)
    quads = sum(1 for p in obj.data.polygons if len(p.vertices) == 4)
    return {
        "ok": True,
        "mode": "remesh",
        "remesh_method": method,
        "tris_in": tris_in,
        "polygons_out": len(obj.data.polygons),
        "quad_ratio": round(quads / max(1, len(obj.data.polygons)), 3),
        "voxel_size": round(voxel, 5),
        "out": os.path.abspath(args.out),
    }


def _mpfb_dynamic_import(suffix: str, key: str):
    for mod_name in list(sys.modules.keys()):
        if mod_name.endswith(suffix):
            mod = importlib.import_module(mod_name)
            if hasattr(mod, key):
                return getattr(mod, key)
    raise ImportError(f"MPFB2 module ending with '{suffix}' not loaded in Blender")


def run_mpfb_human(args) -> dict:
    try:
        HumanService = _mpfb_dynamic_import("mpfb.services.humanservice", "HumanService")
        RigService = _mpfb_dynamic_import("mpfb.services.rigservice", "RigService")
    except ImportError as exc:
        return {
            "ok": False,
            "mode": "mpfb_human",
            "error": "mpfb2_extension_not_installed",
            "detail": str(exc),
            "install_hint": "Install MakeHuman MPFB2 extension into Blender 5.3 Extensions platform",
        }
    # Clear default Cube/Light/Camera without disabling loaded extensions
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    if args.params and os.path.exists(args.params):
        params = json.loads(open(args.params, "r", encoding="utf-8-sig").read())
    else:
        params = json.loads(args.params or "{}")
    bpy.ops.object.select_all(action="DESELECT")
    human = HumanService.create_human(mask_helpers=True, detailed_helpers=False, feet_on_ground=True)
    if params:
        try:
            TargetService = _mpfb_dynamic_import("mpfb.services.targetservice", "TargetService")
            for k in ("gender", "height", "weight", "muscle", "age", "proportions"):
                if k in params:
                    TargetService.set_target_value(human, k, float(params[k]))
            TargetService.reapply_all_details(human)
        except Exception as exc:
            print("MPFB_TARGET_WARN:", exc)
    rig_obj = None
    if args.rig and args.rig != "none":
        try:
            rig_obj = HumanService.add_builtin_rig(human, args.rig)
            if rig_obj is None and human.parent and human.parent.type == "ARMATURE":
                rig_obj = human.parent
        except Exception as exc:
            print("MPFB_RIG_WARN:", exc)

    # Permanently strip MPFB2 HelperGeometry / JointCubes faces (mask modifier isn't applied when export_apply=False!)
    helper_vgs = {
        vg.index for vg in human.vertex_groups
        if vg.name.lower().startswith("helper-") or vg.name.lower() in ("jointcubes", "helpergeometry", "helper_geometry", "hidehelpers")
    }
    if helper_vgs:
        import bmesh
        bm = bmesh.new()
        bm.from_mesh(human.data)
        dlayer = bm.verts.layers.deform.active
        if dlayer is not None:
            kill_verts = [v for v in bm.verts if any(gi in helper_vgs and w > 0.5 for gi, w in v[dlayer].items())]
            if kill_verts:
                bmesh.ops.delete(bm, geom=kill_verts, context="VERTS")
                bm.to_mesh(human.data)
                human.data.update()
        bm.free()
    # Remove any leftover mask modifier so exported weights & geometry stay crisp
    for mod in list(human.modifiers):
        if mod.type == "MASK":
            human.modifiers.remove(mod)
    if not human.data.materials:
        _assign_clay_mat(human, hex_rgb=(0.76, 0.64, 0.56, 1.0))
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    bpy.ops.object.select_all(action="DESELECT")
    human.select_set(True)
    if rig_obj is not None:
        rig_obj.select_set(True)
        bpy.context.view_layer.objects.active = rig_obj
    else:
        bpy.context.view_layer.objects.active = human
    ext = os.path.splitext(args.out)[1].lower()
    if ext in (".glb", ".gltf"):
        bpy.ops.export_scene.gltf(
            filepath=args.out, use_selection=True, export_format="GLB",
            export_apply=False, export_yup=True, export_normals=True, export_materials="EXPORT",
        )
    else:
        _export_obj_or_glb(human, args.out)
    quads = sum(1 for p in human.data.polygons if len(p.vertices) == 4)
    return {
        "ok": True,
        "mode": "mpfb_human",
        "rig": args.rig if rig_obj is not None else "none",
        "polygons": len(human.data.polygons),
        "quad_ratio": round(quads / max(1, len(human.data.polygons)), 3),
        "dims_m": [round(float(x), 4) for x in human.dimensions],
        "out": os.path.abspath(args.out),
    }


def main() -> int:
    t0 = time.perf_counter()
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["creature", "remesh", "mpfb_human"], required=True)
    ap.add_argument("--preset", choices=sorted(CREATURE_PRESETS.keys()), default="dragon_wyvern")
    ap.add_argument("--spec", default="")
    ap.add_argument("--input", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--voxel-size", type=float, default=0.0)
    ap.add_argument("--target-faces", type=int, default=0)
    ap.add_argument("--rig", default="default")
    ap.add_argument("--params", default="{}")
    args = ap.parse_args(argv)

    if args.mode == "creature":
        res = run_creature(args)
    elif args.mode == "remesh":
        res = run_remesh(args)
    else:
        res = run_mpfb_human(args)
    res["elapsed_sec"] = round(time.perf_counter() - t0, 2)
    print("ORGANIC_JSON:" + json.dumps(res, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
