#!/usr/bin/env python3
"""External 3D Asset Sanitizer (ingest_asset.py).

Turns raw downloaded public assets (Sketchfab, Printables, Smithsonian, GitHub)
into clean, grounded, right-scaled, budgeted assets ready for Blender or 3D print:
  1. Unit auto-detection / target size normalization (mm <-> m)
  2. Y-up -> Z-up alignment, XY recentering, z0=0 grounding
  3. Duplicate/degenerate face cleanup, micro-dust component removal
  4. Winding/normal fix + manifold3d watertight repair check
  5. Budgeted decimation via fast_simplification (e.g. 650k -> 80k tris)
  6. Missing texture / external URI check (GLB & OBJ .mtl)
  7. Multi-format export (glb / obj / stl / 3mf) + JSON provenance report

Run with isolated CAD Python (~/.local/share/modeling-3d-cad/.venv via bootstrap_env.py).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import trimesh

try:
    import fast_simplification as fs
except Exception:
    fs = None

try:
    import manifold3d as md
except Exception:
    md = None

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))


def _check_missing_textures(path: Path) -> list[str]:
    missing: list[str] = []
    ext = path.suffix.lower()
    if ext == ".obj":
        mtl_lines = [ln.strip() for ln in path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.startswith("mtllib ")]
        for ml in mtl_lines:
            mtl_p = path.parent / ml.split(None, 1)[1].strip()
            if not mtl_p.exists():
                missing.append(f"missing_mtl:{mtl_p.name}")
                continue
            for ln in mtl_p.read_text(encoding="utf-8", errors="replace").splitlines():
                s = ln.strip()
                if s.lower().startswith(("map_kd ", "map_ks ", "map_bump ", "bump ", "norm ")):
                    tex_name = s.split(None, 1)[1].strip().split()[-1]
                    if not (mtl_p.parent / tex_name).exists():
                        missing.append(f"missing_tex:{tex_name}")
    elif ext == ".glb":
        import qa_gate
        try:
            gltf = qa_gate._read_glb_json(str(path))
        except Exception:
            gltf = {}
        for im in gltf.get("images", []):
            uri = im.get("uri")
            if uri and not str(uri).startswith("data:") and not (path.parent / uri).exists():
                missing.append(f"missing_glb_uri:{uri}")
    return missing


def _export_3mf_mm(mesh: trimesh.Trimesh, out_path: Path, unit_scale: float) -> None:
    """Dependency-free pure-Python 3MF writer (guaranteed unit='millimeter', no lxml needed)."""
    import zipfile
    verts = mesh.vertices * float(unit_scale)
    faces = mesh.faces
    v_lines = [f'          <vertex x="{x:.5f}" y="{y:.5f}" z="{z:.5f}"/>' for x, y, z in verts]
    t_lines = [f'          <triangle v1="{int(a)}" v2="{int(b)}" v3="{int(c)}"/>' for a, b, c in faces]
    model_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
        '  <resources>\n'
        '    <object id="1" type="model">\n'
        '      <mesh>\n'
        '        <vertices>\n'
        + "\n".join(v_lines) + "\n"
        '        </vertices>\n'
        '        <triangles>\n'
        + "\n".join(t_lines) + "\n"
        '        </triangles>\n'
        '      </mesh>\n'
        '    </object>\n'
        '  </resources>\n'
        '  <build>\n'
        '    <item objectid="1"/>\n'
        '  </build>\n'
        '</model>\n'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        '  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
        '</Types>\n'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Target="/3D/3dmodel.model" Id="rel0" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
        '</Relationships>\n'
    )
    with zipfile.ZipFile(str(out_path), "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("3D/3dmodel.model", model_xml)


def _cleanup_mesh(mesh: trimesh.Trimesh, min_comp_ratio: float, repair: bool) -> dict[str, Any]:
    stats: dict[str, Any] = {"verts_in": int(len(mesh.vertices)), "tris_in": int(len(mesh.faces))}
    mesh.update_faces(mesh.unique_faces())
    mesh.update_faces(mesh.nondegenerate_faces())
    mesh.remove_unreferenced_vertices()

    removed_shards = 0
    if min_comp_ratio > 0.0:
        try:
            comps = mesh.split(only_watertight=False)
        except Exception:
            comps = [mesh]
        if len(comps) > 1:
            total_area = max(1e-9, sum(float(c.area) for c in comps))
            kept = [c for c in comps if (float(c.area) / total_area) >= min_comp_ratio]
            if kept:
                removed_shards = len(comps) - len(kept)
                mesh_new = trimesh.util.concatenate(kept)
                mesh.vertices = mesh_new.vertices
                mesh.faces = mesh_new.faces

    if repair:
        try:
            trimesh.repair.fix_normals(mesh)
            trimesh.repair.fix_inversion(mesh)
            trimesh.repair.fill_holes(mesh)
        except Exception:
            pass
    stats["removed_dust_components"] = removed_shards
    stats["verts_clean"] = int(len(mesh.vertices))
    stats["tris_clean"] = int(len(mesh.faces))
    return stats


def _decimate(mesh: trimesh.Trimesh, max_tris: int) -> tuple[trimesh.Trimesh, bool]:
    cur = len(mesh.faces)
    if max_tris <= 0 or cur <= max_tris:
        return mesh, False
    if fs is None:
        return mesh, False
    ratio = 1.0 - (float(max_tris) / float(cur))
    ratio = float(np.clip(ratio, 0.01, 0.995))
    v = np.ascontiguousarray(mesh.vertices, dtype=np.float32)
    f = np.ascontiguousarray(mesh.faces, dtype=np.int64)
    v_out, f_out = fs.simplify(v, f, target_reduction=ratio)
    out = trimesh.Trimesh(vertices=v_out, faces=f_out, process=True)
    return out, True


def _manifold_status(mesh: trimesh.Trimesh) -> dict[str, Any]:
    wt = bool(mesh.is_watertight)
    res: dict[str, Any] = {"trimesh_watertight": wt}
    if md is not None:
        try:
            mm = md.Mesh(
                vert_properties=np.ascontiguousarray(mesh.vertices, dtype=np.float32),
                tri_verts=np.ascontiguousarray(mesh.faces, dtype=np.uint32),
            )
            solid = md.Manifold(mm)
            res["manifold_ok"] = (solid.status() == md.Error.NoError)
            res["manifold_status"] = str(solid.status())
            res["volume"] = round(float(solid.volume()), 4)
        except Exception as exc:
            res["manifold_ok"] = False
            res["manifold_error"] = str(exc)[:120]
    return res


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    p = argparse.ArgumentParser(description="Sanitize external 3D asset (unit/axis/ground/dust/decimate/repair/check).")
    p.add_argument("input", help="Input mesh (.glb/.gltf/.obj/.stl/.3mf)")
    p.add_argument("--out-dir", required=True)
    p.add_argument("--name", default="", help="Output stem (default: <input>_clean)")
    p.add_argument("--exports", default="glb,obj", help="Comma-separated: glb,obj,stl,3mf")
    p.add_argument("--target-size-m", type=float, default=0.0, help="Force max bbox dimension to this size in meters")
    p.add_argument("--space", choices=["m", "mm"], default="m", help="Target working unit for obj/stl/glb (3mf always mm)")
    p.add_argument("--up-axis", choices=["auto", "y", "z"], default="auto")
    p.add_argument("--no-ground", action="store_true")
    p.add_argument("--min-component-ratio", type=float, default=0.002, help="Drop dust shards < ratio of total surface area")
    p.add_argument("--max-tris", type=int, default=80000, help="Decimate via fast_simplification if exceeding budget (0=disable)")
    p.add_argument("--no-repair", action="store_true")
    args = p.parse_args()

    t0 = time.perf_counter()
    inp = Path(args.input).resolve()
    if not inp.exists():
        print(json.dumps({"ok": False, "error": f"file_not_found:{inp}"}))
        return 1
    if inp.suffix.lower() == ".fbx":
        print(json.dumps({"ok": False, "error": "fbx_requires_blender_import_first"}))
        return 2

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = args.name or f"{inp.stem}_clean"

    missing_tex = _check_missing_textures(inp)
    loaded = trimesh.load(str(inp), force="mesh")
    if isinstance(loaded, trimesh.Scene):
        geoms = [g for g in loaded.geometry.values() if isinstance(g, trimesh.Trimesh) and len(g.faces) > 0]
        if not geoms:
            print(json.dumps({"ok": False, "error": "no_geometry_in_scene"}))
            return 1
        mesh = trimesh.util.concatenate(geoms)
    else:
        mesh = loaded

    actions: list[str] = []
    # Axis alignment to Z-up
    ext = inp.suffix.lower()
    if args.up_axis == "y" or (args.up_axis == "auto" and ext in (".glb", ".gltf")):
        rot = np.array([[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], dtype=np.float64)
        mesh.apply_transform(rot)
        actions.append("rot_yup_to_zup")

    # Clean & repair
    clean_stats = _cleanup_mesh(mesh, args.min_component_ratio, repair=(not args.no_repair))
    if clean_stats["removed_dust_components"] > 0:
        actions.append(f"dropped_dust:{clean_stats['removed_dust_components']}")

    # Scale normalization
    max_dim = max(1e-9, float(np.max(mesh.extents)))
    scale_factor = 1.0
    if args.target_size_m > 0.0:
        target = args.target_size_m * (1000.0 if args.space == "mm" else 1.0)
        scale_factor = target / max_dim
        actions.append(f"scaled_to_target:{args.target_size_m}m")
    elif args.space == "m" and max_dim > 25.0:
        scale_factor = 0.001
        actions.append("auto_mm_to_m")
    elif args.space == "mm" and max_dim < 5.0:
        scale_factor = 1000.0
        actions.append("auto_m_to_mm")
    if abs(scale_factor - 1.0) > 1e-6:
        mesh.apply_scale(scale_factor)

    # Decimate if over triangle budget
    mesh, decimated = _decimate(mesh, args.max_tris)
    if decimated:
        actions.append(f"decimated_to:{len(mesh.faces)}_tris")

    # Grounding & XY recenter
    if not args.no_ground:
        lo, hi = mesh.bounds
        cx, cy = (lo[0] + hi[0]) * 0.5, (lo[1] + hi[1]) * 0.5
        mesh.apply_translation([-cx, -cy, -lo[2]])
        actions.append("centered_xy_grounded_z0")

    topo = _manifold_status(mesh)

    exports: dict[str, str] = {}
    want = [x.strip().lower() for x in args.exports.split(",") if x.strip()]
    for fmt in want:
        out_p = out_dir / f"{stem}.{fmt}"
        if fmt == "glb":
            # Export glTF Y-up convention cleanly with guaranteed PBR baseColorFactor AND vertex normals
            mg = mesh.copy()
            rot_inv = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], dtype=np.float64)
            mg.apply_transform(rot_inv)
            if args.space == "mm":
                mg.apply_scale(0.001)
            _ = mg.vertex_normals
            if not getattr(mg.visual, "material", None):
                mg.visual = trimesh.visual.TextureVisuals(
                    material=trimesh.visual.material.PBRMaterial(
                        name="Ingested_Mat",
                        baseColorFactor=[180, 188, 198, 255],
                        metallicFactor=0.05,
                        roughnessFactor=0.65,
                    )
                )
            glb_bytes = trimesh.exchange.gltf.export_glb(mg, include_normals=True)
            out_p.write_bytes(glb_bytes)
        elif fmt == "3mf":
            _export_3mf_mm(mesh, out_p, 1000.0 if args.space == "m" else 1.0)
        elif fmt in ("obj", "stl"):
            mesh.export(str(out_p), file_type=fmt)
        else:
            continue
        exports[fmt] = str(out_p)

    # Optional in-process qa_gate verification
    qa_summary = None
    try:
        import qa_gate
        qa = qa_gate.check_paths(list(exports.values()), max_tris=max(100000, args.max_tris))
        qa_summary = {"overall_passed": qa["overall_passed"], "passed": qa["passed_count"], "failed": qa["failed_count"]}
    except Exception as exc:
        qa_summary = {"error": str(exc)[:120]}

    report = {
        "ok": True,
        "input": str(inp),
        "actions": actions,
        "clean_stats": clean_stats,
        "tris_out": int(len(mesh.faces)),
        "dims_out": [round(float(x), 4) for x in mesh.extents],
        "unit_space": args.space,
        "missing_textures": missing_tex,
        "topology": topo,
        "exports": exports,
        "qa_gate": qa_summary,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }
    rep_p = out_dir / f"{stem}_ingest_report.json"
    rep_p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
