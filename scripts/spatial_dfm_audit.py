#!/usr/bin/env python3
"""Deterministic Spatial QA, DFM/Printability Audit, Silhouette IoU, High-Density
Motion Sweep & Cross-Engine GLB Parity Checker.

Zero LLM tokens. Prefers CAD .venv (trimesh + manifold3d + numpy via bootstrap_env.py);
pure-numpy features (silhouette, parity) also work without trimesh.

Subcommands:
  spatial     Grounding, floating/support graph, unit hints & auto X/Y/Z cross-section SVG
  dfm         Overhang (>45 deg), wall thickness rays, bridge span, best orientation,
              tool-access clearance & FDM/ISO fit tolerance lookup
  silhouette  Foreground mask IoU & aspect ratio delta vs reference PNG
  sweep       High-density (default 120-step) rigid motion collision sweep via manifold3d
  parity      Cross-engine GLB compatibility & visual-drift hazard audit
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import os
import struct
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

try:
    import trimesh
except Exception:
    trimesh = None

try:
    import manifold3d as md
except Exception:
    md = None


FIT_TABLE_MM: dict[str, dict[str, tuple[float, float]]] = {
    "PLA": {"slip": (0.18, 0.30), "close": (0.08, 0.15), "press": (-0.08, 0.00), "snap": (0.15, 0.25)},
    "PETG": {"slip": (0.20, 0.35), "close": (0.10, 0.18), "press": (-0.06, 0.02), "snap": (0.18, 0.28)},
    "ABS": {"slip": (0.22, 0.38), "close": (0.12, 0.20), "press": (-0.10, 0.00), "snap": (0.15, 0.25)},
    "ASA": {"slip": (0.22, 0.38), "close": (0.12, 0.20), "press": (-0.10, 0.00), "snap": (0.15, 0.25)},
    "RESIN": {"slip": (0.08, 0.15), "close": (0.03, 0.08), "press": (-0.04, 0.00), "snap": (0.06, 0.12)},
}


_YUP_TO_ZUP = np.array([[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], dtype=np.float64)


def _require_trimesh():
    if trimesh is None:
        raise RuntimeError("trimesh is required; install prerequisites via scripts/bootstrap_env.py --auto")


def _load_mesh(path: str, *, up_z: bool = False) -> Any:
    _require_trimesh()
    loaded = trimesh.load(path, force="mesh")
    if isinstance(loaded, trimesh.Scene):
        geoms = [g for g in loaded.geometry.values() if isinstance(g, trimesh.Trimesh) and len(g.faces) > 0]
        if not geoms:
            raise ValueError(f"no_mesh_geometry:{path}")
        mesh = trimesh.util.concatenate(geoms)
    else:
        mesh = loaded
    if up_z and Path(path).suffix.lower() in (".glb", ".gltf"):
        mesh.apply_transform(_YUP_TO_ZUP)
    return mesh


def _load_parts(paths: list[str], *, up_z: bool = False) -> list[tuple[str, Any]]:
    _require_trimesh()
    parts: list[tuple[str, Any]] = []
    for p in paths:
        ext = Path(p).suffix.lower()
        loaded = trimesh.load(p, force="scene" if ext in (".glb", ".gltf", ".3mf") else "mesh")
        if isinstance(loaded, trimesh.Scene):
            try:
                geoms = loaded.dump(concatenate=False)
            except Exception:
                geoms = list(loaded.geometry.values())
            valid = [g for g in geoms if isinstance(g, trimesh.Trimesh) and len(g.faces) > 0]
            if not valid:
                continue
            for idx, g in enumerate(valid):
                if up_z and ext in (".glb", ".gltf"):
                    g.apply_transform(_YUP_TO_ZUP)
                label = f"{Path(p).stem}_{idx}" if len(valid) > 1 else Path(p).stem
                parts.append((label, g))
        else:
            if up_z and ext in (".glb", ".gltf"):
                loaded.apply_transform(_YUP_TO_ZUP)
            if len(paths) == 1:
                try:
                    splits = loaded.split(only_watertight=False)
                except Exception:
                    splits = [loaded]
                if len(splits) > 1 and len(splits) <= 64:
                    for idx, s in enumerate(splits):
                        if len(s.faces) > 0:
                            parts.append((f"{Path(p).stem}_c{idx}", s))
                    continue
            parts.append((Path(p).stem, loaded))
    return parts


def _bbox_gap(a_lo: np.ndarray, a_hi: np.ndarray, b_lo: np.ndarray, b_hi: np.ndarray) -> float:
    dx = max(0.0, float(a_lo[0] - b_hi[0]), float(b_lo[0] - a_hi[0]))
    dy = max(0.0, float(a_lo[1] - b_hi[1]), float(b_lo[1] - a_hi[1]))
    dz = max(0.0, float(a_lo[2] - b_hi[2]), float(b_lo[2] - a_hi[2]))
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def _mesh_to_manifold(mesh: Any) -> Any:
    if md is None:
        raise RuntimeError("manifold3d is required")
    v = np.ascontiguousarray(mesh.vertices, dtype=np.float32)
    f = np.ascontiguousarray(mesh.faces, dtype=np.uint32)
    mm = md.Mesh(vert_properties=v, tri_verts=f)
    return md.Manifold(mm)


def _write_cross_sections_svg(mesh: Any, out_svg: str) -> dict[str, Any]:
    """Slice mesh at X/Y/Z mid-planes and emit a crisp 3-panel diagnostic SVG."""
    lo, hi = mesh.bounds
    center = (lo + hi) * 0.5
    planes = [
        ("X-MID (YZ)", [1.0, 0.0, 0.0], (1, 2)),
        ("Y-MID (XZ)", [0.0, 1.0, 0.0], (0, 2)),
        ("Z-MID (XY)", [0.0, 0.0, 1.0], (0, 1)),
    ]
    panel_w, panel_h, pad = 280, 280, 24
    total_w = panel_w * 3 + pad * 4
    total_h = panel_h + pad * 2 + 28
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_w}" height="{total_h}" viewBox="0 0 {total_w} {total_h}">',
        f'<rect width="{total_w}" height="{total_h}" fill="#14171f"/>',
    ]
    counts: dict[str, int] = {}
    for idx, (label, normal, axes) in enumerate(planes):
        ox = pad + idx * (panel_w + pad)
        oy = pad + 24
        parts.append(f'<rect x="{ox}" y="{oy}" width="{panel_w}" height="{panel_h}" fill="#1e2330" stroke="#3b4458" stroke-width="1"/>')
        parts.append(f'<text x="{ox + 8}" y="{oy - 7}" fill="#e6ecf5" font-family="monospace" font-size="12">{label}</text>')
        segs = trimesh.intersections.mesh_plane(mesh, normal, center)
        counts[label] = int(len(segs))
        if len(segs) > 0:
            pts2 = segs[:, :, axes].reshape(-1, 2)
            mn2 = pts2.min(axis=0)
            mx2 = pts2.max(axis=0)
            span = np.maximum(mx2 - mn2, 1e-6)
            sc = min((panel_w - 28) / span[0], (panel_h - 28) / span[1])
            mid2 = (mn2 + mx2) * 0.5
            cx, cy = ox + panel_w * 0.5, oy + panel_h * 0.5
            d_cmds = []
            for s in segs[:4000]:
                x0 = cx + (s[0, axes[0]] - mid2[0]) * sc
                y0 = cy - (s[0, axes[1]] - mid2[1]) * sc
                x1 = cx + (s[1, axes[0]] - mid2[0]) * sc
                y1 = cy - (s[1, axes[1]] - mid2[1]) * sc
                d_cmds.append(f"M{x0:.1f},{y0:.1f}L{x1:.1f},{y1:.1f}")
            parts.append(f'<path d="{"".join(d_cmds)}" stroke="#4fc3f7" stroke-width="1.2" fill="none"/>')
        else:
            parts.append(f'<text x="{ox + panel_w // 2}" y="{oy + panel_h // 2}" text-anchor="middle" fill="#ff8a80" font-family="monospace" font-size="11">EMPTY SLICE</text>')
    parts.append("</svg>")
    out_p = Path(out_svg)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text("\n".join(parts), encoding="utf-8")
    return {"svg": str(out_p), "segment_counts": counts}


# ---------------------------------------------------------------------------
# Subcommand: spatial
# ---------------------------------------------------------------------------

def cmd_spatial(args: argparse.Namespace) -> int:
    t0 = time.perf_counter()
    parts = _load_parts(args.paths, up_z=args.up_z)
    if not parts:
        print(json.dumps({"passed": False, "error": "no_meshes_found"}))
        return 1

    floor_z = float(args.floor_z)
    tol = float(args.tol)
    n = len(parts)
    bounds = [(name, g.bounds[0], g.bounds[1], g) for name, g in parts]
    global_lo = np.min([b[1] for b in bounds], axis=0)
    global_hi = np.max([b[2] for b in bounds], axis=0)
    dims = global_hi - global_lo

    # BFS support graph from any component touching floor_z +/- tol
    grounded = []
    penetrating = []
    adj: dict[int, list[int]] = {i: [] for i in range(n)}
    for i in range(n):
        lo_i = bounds[i][1]
        if lo_i[2] < floor_z - tol:
            penetrating.append({"part": bounds[i][0], "min_z": round(float(lo_i[2]), 5), "depth": round(float(floor_z - lo_i[2]), 5)})
            grounded.append(i)
        elif abs(lo_i[2] - floor_z) <= tol:
            grounded.append(i)
        for j in range(i + 1, n):
            if _bbox_gap(bounds[i][1], bounds[i][2], bounds[j][1], bounds[j][2]) <= tol:
                adj[i].append(j)
                adj[j].append(i)

    visited = set(grounded)
    q = collections.deque(grounded)
    while q:
        u = q.popleft()
        for v in adj[u]:
            if v not in visited:
                visited.add(v)
                q.append(v)

    floating = []
    for i in range(n):
        if i not in visited:
            # Find nearest gap to any other component or floor
            nearest_gap = abs(float(bounds[i][1][2] - floor_z))
            nearest_ref = "floor"
            for j in range(n):
                if j == i:
                    continue
                gap = _bbox_gap(bounds[i][1], bounds[i][2], bounds[j][1], bounds[j][2])
                if gap < nearest_gap:
                    nearest_gap = gap
                    nearest_ref = bounds[j][0]
            floating.append({
                "part": bounds[i][0],
                "min_z": round(float(bounds[i][1][2]), 5),
                "nearest_ref": nearest_ref,
                "gap": round(nearest_gap, 5),
            })

    warnings = []
    errors = []
    if floating:
        errors.append(f"floating_parts:{len(floating)}")
    if penetrating:
        warnings.append(f"ground_penetration:{len(penetrating)}")
    if not grounded:
        errors.append(f"assembly_not_grounded:global_min_z={float(global_lo[2]):.5f}")
    max_dim = float(np.max(dims))
    if max_dim < 0.01:
        warnings.append(f"suspiciously_tiny_dims:max={max_dim:.5f}")
    elif max_dim > 50.0 and any(Path(p).suffix.lower() in (".glb", ".gltf") for p in args.paths):
        warnings.append(f"possible_mm_in_glb:max={max_dim:.2f}")

    sec_info = None
    if args.section_out:
        combined = trimesh.util.concatenate([g for _, g in parts])
        sec_info = _write_cross_sections_svg(combined, args.section_out)

    out = {
        "passed": len(errors) == 0,
        "parts_checked": n,
        "grounded_seeds": [bounds[i][0] for i in grounded],
        "floating_parts": floating,
        "penetrating_parts": penetrating,
        "bbox_min": [round(float(x), 5) for x in global_lo],
        "bbox_max": [round(float(x), 5) for x in global_hi],
        "dims": [round(float(x), 5) for x in dims],
        "cross_sections": sec_info,
        "errors": errors,
        "warnings": warnings,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["passed"] else 1


# ---------------------------------------------------------------------------
# Subcommand: dfm
# ---------------------------------------------------------------------------

def _score_orientation(normals: np.ndarray, areas: np.ndarray, verts: np.ndarray, up_vec: np.ndarray) -> dict[str, Any]:
    up = up_vec / np.linalg.norm(up_vec)
    # Build orthonormal basis with z_axis = up
    h_vals = verts @ up
    h_min = float(h_vals.min())
    z_height = float(h_vals.max() - h_min)
    face_z_proj = normals @ up  # -1 = straight down
    # Vertices on bed
    bed_mask = np.abs(h_vals - h_min) <= max(0.08, z_height * 0.005)
    # Approximate face resting on bed: downward normal AND centroid close to h_min
    on_bed_approx = face_z_proj < -0.95
    overhang_mask = (face_z_proj < -math.cos(math.radians(45.0))) & (~on_bed_approx)
    # Separate true bed contact vs elevated flat bridges
    overhang_area = float(areas[overhang_mask].sum())
    total_area = max(1e-9, float(areas.sum()))
    bed_area_est = float(areas[on_bed_approx].sum()) * float(np.clip(bed_mask.mean() * 4.0, 0.1, 1.0))
    # Lower score is better
    score = (overhang_area / total_area) * 100.0 + (z_height / max(1e-6, z_height + 20.0)) * 20.0 - (bed_area_est / total_area) * 15.0
    return {
        "overhang_pct": round(100.0 * overhang_area / total_area, 2),
        "z_height_mm": round(z_height, 2),
        "bed_contact_ratio": round(float(bed_mask.mean()), 3),
        "score": round(score, 2),
    }


def _ray_mesh_nearest_numpy(tris: np.ndarray, origins: np.ndarray, dirs: np.ndarray, eps: float) -> np.ndarray:
    """Dependency-free chunked Moller-Trumbore nearest positive ray hit distance per ray."""
    n_rays = len(origins)
    v0 = tris[:, 0, :].astype(np.float64)
    e1 = (tris[:, 1, :] - tris[:, 0, :]).astype(np.float64)
    e2 = (tris[:, 2, :] - tris[:, 0, :]).astype(np.float64)
    best = np.full(n_rays, np.inf, dtype=np.float64)
    # Chunk rays to keep peak RAM tiny (< 16 MB even on 100k tris)
    chunk = max(1, min(32, 2_000_000 // max(1, len(tris))))
    for s in range(0, n_rays, chunk):
        ro = origins[s:s + chunk].astype(np.float64)[:, None, :]   # (B, 1, 3)
        rd = dirs[s:s + chunk].astype(np.float64)[:, None, :]      # (B, 1, 3)
        h = np.cross(rd, e2[None, :, :])                           # (B, F, 3)
        det = np.einsum("bfk,fk->bf", h, e1)                       # (B, F)
        valid = np.abs(det) > 1e-10
        inv_det = np.where(valid, 1.0 / np.where(valid, det, 1.0), 0.0)
        tvec = ro - v0[None, :, :]                                 # (B, F, 3)
        u = np.einsum("bfk,bfk->bf", tvec, h) * inv_det
        q = np.cross(tvec, e1[None, :, :])
        v = np.einsum("bfk,bfk->bf", rd, q) * inv_det
        t = np.einsum("bfk,fk->bf", q, e2) * inv_det
        hit = valid & (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1.0 + 1e-6) & (t > eps * 2.0)
        t_masked = np.where(hit, t, np.inf)
        best[s:s + chunk] = t_masked.min(axis=1)
    return best[np.isfinite(best)]


def _estimate_wall_thickness(mesh: Any, max_samples: int = 400) -> dict[str, Any]:
    """Ray-cast inward from face centers along -normal to estimate wall thickness."""
    n_faces = len(mesh.faces)
    if n_faces == 0:
        return {"sampled": 0}
    step = max(1, n_faces // max_samples)
    idx = np.arange(0, n_faces, step)[:max_samples]
    centers = mesh.triangles_center[idx]
    normals = mesh.face_normals[idx]
    scale = float(np.linalg.norm(mesh.extents))
    eps = max(1e-5, scale * 1e-4)
    origins = centers - normals * eps
    dirs = -normals
    dists = np.array([], dtype=np.float64)
    method = "rtree"
    try:
        locs, ray_idx, _ = mesh.ray.intersects_location(ray_origins=origins, ray_directions=dirs, multiple_hits=False)
        if len(locs) > 0:
            dists = np.linalg.norm(locs - origins[ray_idx], axis=1)
            dists = dists[dists > eps * 2.0]
    except Exception:
        # Fallback: dependency-free vectorized NumPy Moller-Trumbore (no rtree required)
        method = "numpy_mt"
        tris = mesh.triangles
        if len(tris) > 60000:
            t_step = max(1, len(tris) // 30000)
            tris = tris[::t_step]
            sub = max(1, len(origins) // 80)
            origins, dirs = origins[::sub], dirs[::sub]
        dists = _ray_mesh_nearest_numpy(tris, origins, dirs, eps)

    if len(dists) == 0:
        return {"sampled": int(len(origins)), "hits": 0, "method": method}
    return {
        "sampled": int(len(origins)),
        "hits": int(len(dists)),
        "method": method,
        "min_mm": round(float(np.min(dists)), 3),
        "p10_mm": round(float(np.percentile(dists, 10)), 3),
        "median_mm": round(float(np.median(dists)), 3),
    }


def _check_tool_access(mesh: Any, screw_spec_path: str, scale_mm: float) -> list[dict[str, Any]]:
    data = json.loads(Path(screw_spec_path).read_text(encoding="utf-8"))
    screws = data if isinstance(data, list) else data.get("screws", [])
    results = []
    # Mesh as manifold for exact intersection check
    part_mf = _mesh_to_manifold(mesh) if md is not None else None
    for sc in screws:
        origin = np.array(sc["origin"], dtype=np.float64) * scale_mm
        axis = np.array(sc["axis"], dtype=np.float64)
        axis = axis / max(1e-9, float(np.linalg.norm(axis)))
        radius = float(sc.get("radius", 4.0)) * scale_mm
        length = float(sc.get("length", 60.0)) * scale_mm
        name = str(sc.get("name", "screw"))
        blocked = False
        overlap_vol = 0.0
        if part_mf is not None:
            cyl = md.Manifold.cylinder(length, radius, radius, 24)
            # Align +Z to axis via rotation matrix
            z = np.array([0.0, 0.0, 1.0])
            c = float(np.clip(np.dot(z, axis), -1.0, 1.0))
            if abs(c - 1.0) < 1e-6:
                R = np.eye(3)
            elif abs(c + 1.0) < 1e-6:
                R = np.diag([1.0, -1.0, -1.0])
            else:
                v = np.cross(z, axis)
                vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
                R = np.eye(3) + vx + (vx @ vx) / (1.0 + c)
            mat = np.zeros((3, 4), dtype=np.float64)
            mat[:3, :3] = R
            mat[:3, 3] = origin
            probe = cyl.transform(mat)
            ov = part_mf ^ probe
            overlap_vol = float(ov.volume())
            blocked = overlap_vol > 1e-3
        results.append({
            "name": name,
            "blocked": blocked,
            "overlap_vol_mm3": round(overlap_vol, 3),
            "tool_radius_mm": round(radius, 2),
            "tool_length_mm": round(length, 2),
        })
    return results


def cmd_dfm(args: argparse.Namespace) -> int:
    t0 = time.perf_counter()
    mesh = _load_mesh(args.mesh, up_z=args.up_z)
    ext = Path(args.mesh).suffix.lower()
    scale_mm = 1.0
    if args.unit == "m" or (args.unit == "auto" and float(np.max(mesh.extents)) < 2.0 and ext != ".3mf"):
        scale_mm = 1000.0
    if abs(scale_mm - 1.0) > 1e-6:
        mesh.apply_scale(scale_mm)

    lo, hi = mesh.bounds
    dims = hi - lo
    normals = mesh.face_normals
    areas = mesh.area_faces
    centroids = mesh.triangles_center
    total_area = max(1e-9, float(areas.sum()))

    bed_z = float(lo[2])
    on_bed = (centroids[:, 2] <= bed_z + 0.15) & (normals[:, 2] < -0.95)
    cos_thresh = math.cos(math.radians(float(args.overhang_deg)))
    overhang_mask = (normals[:, 2] < -cos_thresh) & (~on_bed)
    overhang_area = float(areas[overhang_mask].sum())
    overhang_pct = 100.0 * overhang_area / total_area

    # Horizontal downward elevated bridge check
    bridge_mask = (normals[:, 2] < -0.95) & (centroids[:, 2] > bed_z + 0.4)
    bridge_span = 0.0
    if np.any(bridge_mask):
        bpts = centroids[bridge_mask][:, :2]
        if len(bpts) >= 2:
            span_xy = bpts.max(axis=0) - bpts.min(axis=0)
            bridge_span = float(np.max(span_xy))

    wall = _estimate_wall_thickness(mesh, max_samples=args.ray_samples)
    wt_ok = bool(mesh.is_watertight)

    # Best orientation across 6 cardinal directions
    cand_dirs = {
        "+Z": np.array([0.0, 0.0, 1.0]),
        "-Z": np.array([0.0, 0.0, -1.0]),
        "+X": np.array([1.0, 0.0, 0.0]),
        "-X": np.array([-1.0, 0.0, 0.0]),
        "+Y": np.array([0.0, 1.0, 0.0]),
        "-Y": np.array([0.0, -1.0, 0.0]),
    }
    orient_scores = {k: _score_orientation(normals, areas, mesh.vertices, v) for k, v in cand_dirs.items()}
    best_orient = min(orient_scores.items(), key=lambda kv: kv[1]["score"])[0]

    tool_checks = _check_tool_access(mesh, args.screw_spec, scale_mm) if args.screw_spec else []
    errors, warnings = [], []
    if not wt_ok:
        errors.append("non_watertight_mesh")
    if overhang_pct > 25.0:
        warnings.append(f"high_overhang_supports_likely:{overhang_pct:.1f}%")
    elif overhang_pct > 8.0:
        warnings.append(f"moderate_overhang:{overhang_pct:.1f}%")
    if bridge_span > 25.0:
        warnings.append(f"long_bridge_span:{bridge_span:.1f}mm")
    p10 = wall.get("p10_mm")
    if p10 is not None:
        if p10 < 0.8:
            errors.append(f"thin_wall_critical:p10={p10}mm(<0.8mm)")
        elif p10 < 1.2:
            warnings.append(f"thin_wall_warn:p10={p10}mm(<1.2mm)")
    blocked = [t["name"] for t in tool_checks if t["blocked"]]
    if blocked:
        errors.append(f"tool_access_blocked:{','.join(blocked)}")

    mat_key = args.material.upper()
    out = {
        "passed": len(errors) == 0,
        "mesh": str(args.mesh),
        "scale_applied_to_mm": scale_mm,
        "dims_mm": [round(float(x), 2) for x in dims],
        "tris": int(len(mesh.faces)),
        "watertight": wt_ok,
        "overhang": {
            "angle_deg": float(args.overhang_deg),
            "area_mm2": round(overhang_area, 1),
            "area_pct": round(overhang_pct, 2),
            "risk": "high" if overhang_pct > 25.0 else ("medium" if overhang_pct > 8.0 else "low"),
        },
        "bridge_max_span_mm": round(bridge_span, 2),
        "wall_thickness": wall,
        "best_print_orientation": best_orient,
        "orientation_scores": orient_scores,
        "tool_access": tool_checks,
        "fit_tolerances_mm": FIT_TABLE_MM.get(mat_key, FIT_TABLE_MM["PLA"]),
        "errors": errors,
        "warnings": warnings,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["passed"] else 1


# ---------------------------------------------------------------------------
# Subcommand: silhouette
# ---------------------------------------------------------------------------

def _extract_fg_mask(rgb: np.ndarray) -> np.ndarray:
    f = rgb.astype(np.float32)
    h, w, _ = f.shape
    border = np.concatenate([f[0, :], f[-1, :], f[:, 0], f[:, -1]], axis=0)
    bg = np.median(border, axis=0)
    dist = np.linalg.norm(f - bg.reshape(1, 1, 3), axis=2)
    # Adaptive threshold via MAD of border distance + minimum floor
    bdist = np.linalg.norm(border - bg.reshape(1, 3), axis=1)
    thresh = max(24.0, float(np.median(bdist)) + 4.5 * float(np.median(np.abs(bdist - np.median(bdist))) + 1.0))
    return dist > thresh


def _normalize_mask(mask: np.ndarray, size: int = 256) -> tuple[np.ndarray, float]:
    ys, xs = np.where(mask)
    if len(ys) == 0:
        return np.zeros((size, size), dtype=bool), 0.0
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    crop = mask[y0:y1, x0:x1]
    ch, cw = crop.shape
    aspect = cw / max(1.0, float(ch))
    sc = min((size - 16) / max(1.0, float(cw)), (size - 16) / max(1.0, float(ch)))
    nw = max(1, int(round(cw * sc)))
    nh = max(1, int(round(ch * sc)))
    # Nearest-neighbor resize pure numpy
    ry = np.linspace(0, ch - 1, nh).round().astype(np.int32)
    rx = np.linspace(0, cw - 1, nw).round().astype(np.int32)
    resized = crop[ry][:, rx]
    canvas = np.zeros((size, size), dtype=bool)
    oy = (size - nh) // 2
    ox = (size - nw) // 2
    canvas[oy:oy + nh, ox:ox + nw] = resized
    return canvas, aspect


def cmd_silhouette(args: argparse.Namespace) -> int:
    import qa_gate
    t0 = time.perf_counter()
    ren = qa_gate.read_png(args.render)
    ref = qa_gate.read_png(args.reference)
    m_ren, asp_ren = _normalize_mask(_extract_fg_mask(ren), args.size)
    m_ref, asp_ref = _normalize_mask(_extract_fg_mask(ref), args.size)
    inter = int(np.logical_and(m_ren, m_ref).sum())
    union = int(np.logical_or(m_ren, m_ref).sum())
    iou = float(inter / max(1, union))
    asp_delta_pct = 100.0 * abs(asp_ren - asp_ref) / max(1e-6, asp_ref)

    if args.out:
        vis = np.zeros((args.size, args.size, 3), dtype=np.uint8)
        vis[m_ren & m_ref] = (235, 240, 245)  # overlap = white
        vis[m_ren & ~m_ref] = (64, 210, 120)  # render only = green
        vis[~m_ren & m_ref] = (235, 80, 80)   # missing vs ref = red
        qa_gate.write_png(args.out, vis)

    passed = iou >= float(args.min_iou)
    out = {
        "passed": passed,
        "iou": round(iou, 4),
        "min_iou": float(args.min_iou),
        "aspect_render": round(asp_ren, 3),
        "aspect_reference": round(asp_ref, 3),
        "aspect_delta_pct": round(asp_delta_pct, 2),
        "diff_png": str(args.out) if args.out else None,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if passed else 1


# ---------------------------------------------------------------------------
# Subcommand: sweep (high-density rigid motion collision sweep)
# ---------------------------------------------------------------------------

def _rot_matrix_4x4(axis: np.ndarray, deg: float, pivot: np.ndarray) -> np.ndarray:
    a = axis / max(1e-9, float(np.linalg.norm(axis)))
    th = math.radians(deg)
    c, s = math.cos(th), math.sin(th)
    x, y, z = a
    R = np.array([
        [c + x * x * (1 - c), x * y * (1 - c) - z * s, x * z * (1 - c) + y * s],
        [y * x * (1 - c) + z * s, c + y * y * (1 - c), y * z * (1 - c) - x * s],
        [z * x * (1 - c) - y * s, z * y * (1 - c) + x * s, c + z * z * (1 - c)],
    ], dtype=np.float64)
    M = np.eye(4, dtype=np.float64)
    M[:3, :3] = R
    M[:3, 3] = pivot - R @ pivot
    return M


def _part_transform_at(motion: dict[str, Any], t_frac: float) -> np.ndarray:
    kind = str(motion.get("kind", "static")).lower()
    if kind == "static":
        return np.eye(4, dtype=np.float64)
    if kind == "rotate":
        pivot = np.array(motion.get("pivot", [0.0, 0.0, 0.0]), dtype=np.float64)
        axis = np.array(motion.get("axis", [0.0, 0.0, 1.0]), dtype=np.float64)
        a0 = float(motion.get("start_deg", 0.0))
        a1 = float(motion.get("end_deg", 360.0))
        return _rot_matrix_4x4(axis, a0 + (a1 - a0) * t_frac, pivot)
    if kind == "translate_sin":
        axis = np.array(motion.get("axis", [1.0, 0.0, 0.0]), dtype=np.float64)
        axis = axis / max(1e-9, float(np.linalg.norm(axis)))
        amp = float(motion.get("amplitude", 10.0))
        phase = float(motion.get("phase_deg", 0.0))
        offset = np.array(motion.get("offset", [0.0, 0.0, 0.0]), dtype=np.float64)
        M = np.eye(4, dtype=np.float64)
        M[:3, 3] = offset + axis * (amp * math.sin(math.radians(360.0 * t_frac + phase)))
        return M
    raise ValueError(f"unknown_motion_kind:{kind}")


def cmd_sweep(args: argparse.Namespace) -> int:
    if md is None:
        raise RuntimeError("manifold3d is required for sweep")
    t0 = time.perf_counter()
    spec_path = Path(args.spec).resolve()
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    base_dir = spec_path.parent
    steps = int(args.steps or spec.get("steps", 120))
    vol_tol = float(spec.get("vol_tol", 1e-2))

    loaded = []
    for p in spec["parts"]:
        fp = p["file"] if os.path.isabs(p["file"]) else str(base_dir / p["file"])
        m = _load_mesh(fp, up_z=bool(p.get("up_z", False)))
        mf = _mesh_to_manifold(m)
        loaded.append({
            "id": p["id"],
            "mesh": m,
            "manifold": mf,
            "motion": p.get("motion", {"kind": "static"}),
            "corners": trimesh.bounds.corners(m.bounds),
        })

    ignore_pairs = {tuple(sorted(pair)) for pair in spec.get("ignore_pairs", [])}
    collisions = []
    broad_checks = 0
    exact_checks = 0

    for si in range(steps):
        t_frac = si / float(steps)
        angle_deg = round(360.0 * t_frac, 2)
        mats = [_part_transform_at(item["motion"], t_frac) for item in loaded]
        # Transformed AABBs for fast broad-phase reject
        aabbs = []
        for item, M in zip(loaded, mats):
            ch = np.hstack([item["corners"], np.ones((8, 1))]) @ M.T
            pts = ch[:, :3]
            aabbs.append((pts.min(axis=0), pts.max(axis=0)))
        for i in range(len(loaded)):
            for j in range(i + 1, len(loaded)):
                key = tuple(sorted((loaded[i]["id"], loaded[j]["id"])))
                if key in ignore_pairs:
                    continue
                if loaded[i]["motion"].get("kind", "static") == "static" and loaded[j]["motion"].get("kind", "static") == "static" and si > 0:
                    continue
                broad_checks += 1
                if _bbox_gap(aabbs[i][0], aabbs[i][1], aabbs[j][0], aabbs[j][1]) > 0.0:
                    continue
                exact_checks += 1
                mfi = loaded[i]["manifold"].transform(mats[i][:3, :])
                mfj = loaded[j]["manifold"].transform(mats[j][:3, :])
                ov_vol = float((mfi ^ mfj).volume())
                if ov_vol > vol_tol:
                    collisions.append({
                        "step": si,
                        "deg": angle_deg,
                        "pair": [loaded[i]["id"], loaded[j]["id"]],
                        "overlap_vol": round(ov_vol, 3),
                    })

    max_ov = max((c["overlap_vol"] for c in collisions), default=0.0)
    out = {
        "passed": len(collisions) == 0,
        "steps": steps,
        "broad_checks": broad_checks,
        "exact_boolean_checks": exact_checks,
        "collision_count": len(collisions),
        "max_overlap_vol": max_ov,
        "sample_collisions": collisions[:12],
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["passed"] else 1


# ---------------------------------------------------------------------------
# Subcommand: parity (cross-engine GLB visual/compat check)
# ---------------------------------------------------------------------------

def cmd_parity(args: argparse.Namespace) -> int:
    import qa_gate
    t0 = time.perf_counter()
    gltf = qa_gate._read_glb_json(args.glb)

    warnings, blockers = [], []
    mats = gltf.get("materials", [])
    blend_mats = []
    double_sided = []
    ext_drift = set()
    for i, m in enumerate(mats):
        nm = m.get("name", f"mat_{i}")
        if m.get("alphaMode") == "BLEND":
            blend_mats.append(nm)
        if m.get("doubleSided"):
            double_sided.append(nm)
        for ek in (m.get("extensions") or {}).keys():
            if ek in (
                "KHR_materials_transmission", "KHR_materials_volume",
                "KHR_materials_sheen", "KHR_materials_clearcoat",
                "KHR_materials_iridescence", "KHR_materials_ior",
            ):
                ext_drift.add(ek)

    if blend_mats:
        warnings.append(f"alpha_blend_sorting_risk:{','.join(blend_mats[:6])}")
    if double_sided and len(double_sided) >= max(2, len(mats) // 2):
        warnings.append(f"double_sided_overuse:{len(double_sided)}/{len(mats)}")
    if ext_drift:
        warnings.append(f"cross_engine_pbr_extension_drift:{','.join(sorted(ext_drift))}")

    ext_uris = [im.get("uri") for im in gltf.get("images", []) if im.get("uri") and not str(im["uri"]).startswith("data:")]
    if ext_uris:
        blockers.append(f"non_embedded_image_uris:{len(ext_uris)}")

    scaled_nodes = []
    for ni, nd in enumerate(gltf.get("nodes", [])):
        sc = nd.get("scale")
        if sc and any(abs(v - 1.0) > 1e-3 for v in sc):
            scaled_nodes.append(nd.get("name", f"node_{ni}"))
    if scaled_nodes:
        warnings.append(f"non_unit_node_scale:{len(scaled_nodes)}")

    missing_normals = 0
    vcolor_only = 0
    for mesh in gltf.get("meshes", []):
        for prim in mesh.get("primitives", []):
            attrs = prim.get("attributes", {})
            if "NORMAL" not in attrs:
                missing_normals += 1
            if "COLOR_0" in attrs and "TEXCOORD_0" not in attrs:
                vcolor_only += 1
    if missing_normals:
        warnings.append(f"primitives_missing_normals:{missing_normals}")
    if vcolor_only:
        warnings.append(f"vertex_color_without_uv:{vcolor_only}")

    out = {
        "passed": len(blockers) == 0,
        "glb": str(args.glb),
        "materials": len(mats),
        "images": len(gltf.get("images", [])),
        "animations": len(gltf.get("animations", [])),
        "blockers": blockers,
        "warnings": warnings,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["passed"] else 1


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    p = argparse.ArgumentParser(description="Spatial QA, DFM, Silhouette IoU, Motion Sweep & Cross-Engine GLB Parity")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_sp = sub.add_parser("spatial", help="Grounding, floating/support graph & auto X/Y/Z cross-section SVG")
    p_sp.add_argument("paths", nargs="+")
    p_sp.add_argument("--floor-z", type=float, default=0.0)
    p_sp.add_argument("--tol", type=float, default=0.005)
    p_sp.add_argument("--up-z", action="store_true", help="Convert glTF Y-up inputs to Z-up")
    p_sp.add_argument("--section-out", default="", help="Optional X/Y/Z mid-plane SVG output path")

    p_df = sub.add_parser("dfm", help="FDM/DFM printability & tool-access audit")
    p_df.add_argument("mesh")
    p_df.add_argument("--unit", choices=["auto", "mm", "m"], default="auto")
    p_df.add_argument("--up-z", action="store_true")
    p_df.add_argument("--overhang-deg", type=float, default=45.0)
    p_df.add_argument("--ray-samples", type=int, default=350)
    p_df.add_argument("--material", default="PLA")
    p_df.add_argument("--screw-spec", default="", help="Optional JSON list of {name,origin,axis,radius,length}")

    p_si = sub.add_parser("silhouette", help="Compare render vs reference foreground silhouette IoU")
    p_si.add_argument("--render", required=True)
    p_si.add_argument("--reference", required=True)
    p_si.add_argument("--size", type=int, default=256)
    p_si.add_argument("--min-iou", type=float, default=0.65)
    p_si.add_argument("--out", default="", help="Optional overlay diff PNG")

    p_sw = sub.add_parser("sweep", help="High-density rigid motion collision sweep via manifold3d")
    p_sw.add_argument("--spec", required=True)
    p_sw.add_argument("--steps", type=int, default=0)

    p_pa = sub.add_parser("parity", help="Cross-engine GLB visual/compat audit")
    p_pa.add_argument("glb")

    args = p.parse_args()
    return {
        "spatial": cmd_spatial,
        "dfm": cmd_dfm,
        "silhouette": cmd_silhouette,
        "sweep": cmd_sweep,
        "parity": cmd_parity,
    }[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
