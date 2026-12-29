#!/usr/bin/env python3
"""Unified CAD MCP Server — Portable manifold3d CAD, mesh audit, section/plate drawings & optional bob/sculta integration.

Exposes 5 unified high-leverage tools:
  1. cad_build    — One-shot build (native manifold3d standard CAD | optional bob script / gen_asset archetype)
                    + pure-Python weld + watertight audit + sections + 3MF/GLB/STL/OBJ/PNG/GIF + qa_gate
  2. cad_audit    — Arbitrary-path inspect/repair/simplify/pairwise interference check/export
  3. cad_drawing  — Multi-plane SVG/DXF cross-sections + CNC/laser plate_drawing (A3 PDF/DXF/CSV/STL/3MF)
  4. cad_motion   — Kinematics (assembly_motion collision sweep + optional slider_crank/four_bar/cam/planetary)
  5. cad_preview  — Live interactive browser + phone 3D preview via optional bob-live.py

Runs inside the isolated CAD .venv created by `scripts/bootstrap_env.py`
(includes manifold3d, trimesh, fast_simplification, ezdxf, numpy, PIL, pydantic, mcp).
# SPDX-License-Identifier: GPL-3.0-or-later
"""
from __future__ import annotations

import atexit
import contextvars
import hashlib
import http.client
import importlib
import io
import itertools
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import manifold3d as md
import numpy as np
from mcp.server.fastmcp import FastMCP

# ---------------------------------------------------------------------------
# Portable Path Resolution (zero hardcoded user paths; optional sculta/bob)
# ---------------------------------------------------------------------------

_THIS_FILE = Path(__file__).resolve()
_REPO_SCRIPTS = _THIS_FILE.parent.parent / "scripts"
_DEFAULT_SKILL_SCRIPTS = Path.home() / ".gemini" / "config" / "skills" / "modeling-3d-pipeline" / "scripts"
SKILL_SCRIPTS_DIR = (
    Path(os.environ["MODELING_SKILL_SCRIPTS"]).expanduser()
    if os.environ.get("MODELING_SKILL_SCRIPTS")
    else (_REPO_SCRIPTS if (_REPO_SCRIPTS / "env_paths.py").exists() else _DEFAULT_SKILL_SCRIPTS)
)
if SKILL_SCRIPTS_DIR.is_dir() and str(SKILL_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILL_SCRIPTS_DIR))

try:
    import env_paths as _env_paths
except Exception:
    _env_paths = None  # type: ignore[assignment]

SCULTA_TOOLS_DIR: Path | None = (
    _env_paths.find_sculta_tools_dir()
    if _env_paths is not None
    else (Path(os.environ["SCULTA_TOOLS_DIR"]) if os.environ.get("SCULTA_TOOLS_DIR") else None)
)
if SCULTA_TOOLS_DIR is not None and not SCULTA_TOOLS_DIR.is_dir():
    SCULTA_TOOLS_DIR = None
_HAS_SCULTA = SCULTA_TOOLS_DIR is not None
if SCULTA_TOOLS_DIR is not None and str(SCULTA_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(SCULTA_TOOLS_DIR))

BOB_CMD: str = (
    (_env_paths.find_bob() if _env_paths is not None else None)
    or os.environ.get("MODELING_BOB_BIN")
    or os.environ.get("BOB")
    or (shutil.which("bob.cmd") or shutil.which("bob") or "")
)
BOB_LIVE_PY = Path(
    os.environ.get("BOB_LIVE_PY") or str(Path.home() / ".local" / "bin" / "bob-live.py")
)
_live_py_env = os.environ.get("BOB_LIVE_PYTHON")
if _live_py_env and Path(_live_py_env).exists():
    BOB_LIVE_PY_EXE = Path(_live_py_env)
else:
    _py_cand = Path.home() / ".local" / "bin" / "python3.15.exe"
    BOB_LIVE_PY_EXE = _py_cand if _py_cand.exists() else Path(sys.executable)

GEN_ASSET_PY = SKILL_SCRIPTS_DIR / "gen_asset.py"
QA_GATE_PY = SKILL_SCRIPTS_DIR / "qa_gate.py"
DEFAULT_WORK_DIR = Path(os.environ.get("UNIFIED_CAD_OUT_DIR") or str(Path.home() / "unified-cad-out"))

_LAZY_LOCK = threading.RLock()


# ---------------------------------------------------------------------------
# Pure-Python Fallbacks (used automatically when sculta-rattle is absent)
# ---------------------------------------------------------------------------

class _FallbackThreeMF:
    _NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"

    @classmethod
    def package(cls, points: np.ndarray, faces: np.ndarray) -> bytes:
        buf = io.BytesIO()
        v_lines = "\n".join(
            f'          <vertex x="{x:.6f}" y="{y:.6f}" z="{z:.6f}" />'
            for x, y, z in np.asarray(points, dtype=np.float64).tolist()
        )
        t_lines = "\n".join(
            f'          <triangle v1="{int(a)}" v2="{int(b)}" v3="{int(c)}" />'
            for a, b, c in np.asarray(faces, dtype=np.int64).tolist()
        )
        model_xml = (
            f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<model unit="millimeter" xml:lang="en-US" xmlns="{cls._NS}">\n'
            f'  <resources>\n'
            f'    <object id="1" type="model">\n'
            f'      <mesh>\n'
            f'        <vertices>\n{v_lines}\n        </vertices>\n'
            f'        <triangles>\n{t_lines}\n        </triangles>\n'
            f'      </mesh>\n'
            f'    </object>\n'
            f'  </resources>\n'
            f'  <build>\n    <item objectid="1" />\n  </build>\n'
            f'</model>\n'
        )
        content_types = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
            '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml" />\n'
            '  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml" />\n'
            '</Types>\n'
        )
        rels = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
            '  <Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel" />\n'
            '</Relationships>\n'
        )
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types)
            zf.writestr("_rels/.rels", rels)
            zf.writestr("3D/3dmodel.model", model_xml)
        return buf.getvalue()

    @classmethod
    def unpack(cls, path: str) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
        with zipfile.ZipFile(path, "r") as zf:
            model_names = [n for n in zf.namelist() if n.lower().endswith(".model")]
            if not model_names:
                raise ValueError(f"No .model payload inside 3MF: {path}")
            root = ET.fromstring(zf.read(model_names[0]))
        pts: list[list[float]] = []
        faces: list[list[int]] = []
        for el in root.iter():
            tag = el.tag.rsplit("}", 1)[-1]
            if tag == "vertex":
                pts.append([float(el.attrib["x"]), float(el.attrib["y"]), float(el.attrib["z"])])
            elif tag == "triangle":
                faces.append([int(el.attrib["v1"]), int(el.attrib["v2"]), int(el.attrib["v3"])])
        return np.asarray(pts, dtype=np.float64), np.asarray(faces, dtype=np.int64), {"unit": root.attrib.get("unit", "millimeter")}


class _FallbackMeshOps:
    @staticmethod
    def repair_mesh(points: np.ndarray, faces: np.ndarray, fill: bool = False) -> tuple[np.ndarray, np.ndarray, int]:
        import trimesh
        m = trimesh.Trimesh(vertices=points, faces=faces, process=True)
        trimesh.repair.fix_normals(m)
        if fill:
            trimesh.repair.fill_holes(m)
        new_pts = np.asarray(m.vertices, dtype=np.float64)
        new_faces = np.asarray(m.faces, dtype=np.int64)
        return new_pts, new_faces, abs(int(len(new_faces)) - int(len(faces)))

    @staticmethod
    def simplify_mesh(points: np.ndarray, faces: np.ndarray, target_tris: int) -> tuple[np.ndarray, np.ndarray]:
        import fast_simplification
        cur = max(1, len(faces))
        if target_tris >= cur:
            return points, faces
        red = max(0.0, min(0.99, 1.0 - float(target_tris) / float(cur)))
        pts_out, faces_out = fast_simplification.simplify(points.astype(np.float32), faces.astype(np.int32), target_reduction=red)
        return np.asarray(pts_out, dtype=np.float64), np.asarray(faces_out, dtype=np.int64)


class _FallbackAssembly:
    @staticmethod
    def check_pairs(solids: dict[str, dict[str, Any]], tolerance: float = 1e-6) -> list[dict[str, Any]]:
        results = []
        keys = list(solids.keys())
        for k1, k2 in itertools.combinations(keys, 2):
            b1, b2 = solids[k1]["bounds"], solids[k2]["bounds"]
            if np.any(b1[1] + tolerance < b2[0]) or np.any(b2[1] + tolerance < b1[0]):
                results.append({"part_a": k1, "part_b": k2, "status": "ok", "intersection_volume": 0.0})
                continue
            inter = solids[k1]["solid"] ^ solids[k2]["solid"]
            vol = 0.0 if inter.is_empty() else float(inter.volume())
            status = "interference" if vol > float(tolerance) else "ok"
            results.append({"part_a": k1, "part_b": k2, "status": status, "intersection_volume": round(vol, 6)})
        return results


class _FallbackSectionExport:
    @staticmethod
    def section_bytes(loops: list[np.ndarray], fmt: str) -> tuple[list[float], float, bytes]:
        all_pts = np.vstack(loops)
        lo, hi = all_pts.min(axis=0), all_pts.max(axis=0)
        extents = [float(hi[0] - lo[0]), float(hi[1] - lo[1])]
        perim = 0.0
        for lp in loops:
            nxt = np.roll(lp, -1, axis=0)
            perim += float(np.linalg.norm(nxt - lp, axis=1).sum())
        if fmt == "dxf":
            import ezdxf
            doc = ezdxf.new("R2010")
            msp = doc.modelspace()
            for lp in loops:
                msp.add_lwpolyline([(float(x), float(y)) for x, y in lp], close=True)
            sio = io.StringIO()
            doc.write(sio)
            return extents, perim, sio.getvalue().encode("utf-8")
        w = max(1e-3, extents[0])
        h = max(1e-3, extents[1])
        pad = max(w, h) * 0.06
        sw = max(w, h) * 0.004
        path_d = " ".join(
            "M " + " L ".join(f"{float(x):.4f} {float(hi[1] - (y - lo[1])):.4f}" for x, y in lp) + " Z"
            for lp in loops
        )
        svg = (
            f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<svg xmlns="http://www.w3.org/2000/svg" width="800" height="800" '
            f'viewBox="{lo[0] - pad:.4f} {lo[1] - pad:.4f} {w + 2 * pad:.4f} {h + 2 * pad:.4f}">\n'
            f'  <path d="{path_d}" fill="none" stroke="#111111" stroke-width="{sw:.5f}" />\n'
            f'</svg>\n'
        )
        return extents, perim, svg.encode("utf-8")


class _FallbackAssemblyMotion:
    @staticmethod
    def sweep(
        loaded: dict[str, dict[str, Any]],
        moving: str,
        travel: tuple[float, float, float],
        rotation_deg: tuple[float, float, float],
        pivot: tuple[float, float, float],
        samples: int,
        tolerance: float,
    ) -> tuple[dict[str, Any], bytes, bytes | None]:
        if moving not in loaded:
            raise KeyError(f"Unknown moving part: {moving}")
        base_solid = loaded[moving]["solid"]
        rows = ["step,t,min_clearance_or_vol,interfering_parts"]
        collisions = 0
        max_vol = 0.0
        for i in range(int(samples)):
            t = float(i) / max(1, int(samples) - 1)
            s = base_solid
            if any(abs(a) > 1e-9 for a in rotation_deg):
                ang = tuple(float(a) * t for a in rotation_deg)
                s = s.translate((-pivot[0], -pivot[1], -pivot[2])).rotate(ang).translate(pivot)
            if any(abs(v) > 1e-9 for v in travel):
                s = s.translate(tuple(float(v) * t for v in travel))
            hit = []
            step_vol = 0.0
            for pname, pdata in loaded.items():
                if pname == moving:
                    continue
                inter = s ^ pdata["solid"]
                v = 0.0 if inter.is_empty() else float(inter.volume())
                if v > float(tolerance):
                    hit.append(pname)
                    step_vol = max(step_vol, v)
            if hit:
                collisions += 1
                max_vol = max(max_vol, step_vol)
            rows.append(f"{i},{t:.4f},{step_vol:.6g},{'|'.join(hit)}")
        report = {
            "moving": moving,
            "samples": int(samples),
            "collisions": collisions,
            "passed": collisions == 0,
            "max_intersection_volume": round(max_vol, 6),
        }
        return report, ("\n".join(rows) + "\n").encode("utf-8"), None


_FALLBACK_MODS: dict[str, Any] = {
    "three_mf": _FallbackThreeMF,
    "mesh_ops": _FallbackMeshOps,
    "assembly": _FallbackAssembly,
    "section_export": _FallbackSectionExport,
    "assembly_motion": _FallbackAssemblyMotion,
}


class _LazyMod:
    """Thread-safe lazy module proxy with pure-Python fallbacks when sculta-rattle is absent."""
    __slots__ = ("_name", "_mod")

    def __init__(self, name: str) -> None:
        object.__setattr__(self, "_name", name)
        object.__setattr__(self, "_mod", None)

    def _load(self) -> Any:
        m = object.__getattribute__(self, "_mod")
        if m is None:
            with _LAZY_LOCK:
                m = object.__getattribute__(self, "_mod")
                if m is None:
                    name = object.__getattribute__(self, "_name")
                    if _HAS_SCULTA:
                        m = importlib.import_module(name)
                    elif name in _FALLBACK_MODS:
                        m = _FALLBACK_MODS[name]
                    else:
                        raise RuntimeError(
                            f"Optional sculta module '{name}' not installed (set SCULTA_TOOLS_DIR or use "
                            f"cad_part primitives / build123d occt_cad_runner.py / cad_audit / section drawings)."
                        )
                    object.__setattr__(self, "_mod", m)
        return m

    def __getattr__(self, item: str) -> Any:
        return getattr(self._load(), item)


assembly: Any = _LazyMod("assembly")
assembly_motion: Any = _LazyMod("assembly_motion")
four_bar: Any = _LazyMod("four_bar")
mechanical: Any = _LazyMod("mechanical")
mesh_ops: Any = _LazyMod("mesh_ops")
planetary_motion: Any = _LazyMod("planetary_motion")
plate_drawing: Any = _LazyMod("plate_drawing")
radial_cam: Any = _LazyMod("radial_cam")
section_export: Any = _LazyMod("section_export")
slider_crank: Any = _LazyMod("slider_crank")
three_mf: Any = _LazyMod("three_mf")

# ---------------------------------------------------------------------------
# Per-call thread-local output dir (eliminates fixed sculta-models jail)
# ---------------------------------------------------------------------------

_ACTIVE_OUT_DIR: contextvars.ContextVar[Path] = contextvars.ContextVar("_ACTIVE_OUT_DIR", default=DEFAULT_WORK_DIR)
_OUT_LOCK = threading.Lock()
_PREVIEWS: dict[str, tuple[subprocess.Popen, dict[str, Any]]] = {}
_PREVIEWS_LOCK = threading.Lock()
_QA_GATE_MOD: Any = None
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _current_out_dir() -> Path:
    return _ACTIVE_OUT_DIR.get()


def _set_out_dir(path: str | Path | None) -> tuple[Path, contextvars.Token[Path]]:
    d = Path(path).resolve() if path else DEFAULT_WORK_DIR
    d.mkdir(parents=True, exist_ok=True)
    token = _ACTIVE_OUT_DIR.set(d)
    return d, token


def _write_output(prefix: str, suffix: str, data: bytes) -> str:
    out_dir = _current_out_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_prefix = re.sub(r"[^A-Za-z0-9_.-]+", "_", prefix).strip("_") or "out"
    suf = suffix.lstrip(".")
    with tempfile.NamedTemporaryFile(dir=out_dir, prefix=f"{safe_prefix}-", suffix=f".{suf}", delete=False) as f:
        f.write(data)
        return str(Path(f.name).resolve())


def _write_named_file(out_dir: Path, filename: str, data: bytes) -> str:
    out_dir.mkdir(parents=True, exist_ok=True)
    fp = out_dir / filename
    fp.write_bytes(data)
    return str(fp.resolve())


def _binary_stl(points: np.ndarray, faces: np.ndarray) -> bytes:
    tris = points[faces].astype(np.float32)
    n = len(tris)
    v1 = tris[:, 1] - tris[:, 0]
    v2 = tris[:, 2] - tris[:, 0]
    normals = np.cross(v1, v2)
    norms = np.linalg.norm(normals, axis=1, keepdims=True)
    normals = np.divide(normals, norms, out=np.zeros_like(normals), where=norms > 1e-12).astype(np.float32)
    header = b"unified-cad binary STL".ljust(80, b"\x00")
    dt = np.dtype([("n", "<3f4"), ("v0", "<3f4"), ("v1", "<3f4"), ("v2", "<3f4"), ("attr", "<u2")])
    buf = np.empty(n, dtype=dt)
    buf["n"] = normals
    buf["v0"] = tris[:, 0]
    buf["v1"] = tris[:, 1]
    buf["v2"] = tris[:, 2]
    buf["attr"] = 0
    return header + struct.pack("<I", n) + buf.tobytes()


def _obj_bytes(points: np.ndarray, faces: np.ndarray, name: str = "model") -> bytes:
    lines = [f"o {name}"]
    lines.extend(f"v {x:.8g} {y:.8g} {z:.8g}" for x, y, z in points.tolist())
    lines.extend(f"f {a + 1} {b + 1} {c + 1}" for a, b, c in faces.tolist())
    return ("\n".join(lines) + "\n").encode("utf-8")


def _parse_rgba(color: Any, default: tuple[float, float, float, float] = (0.55, 0.62, 0.70, 1.0)) -> list[float]:
    if color is None:
        return list(default)
    if isinstance(color, str):
        s = color.strip().lstrip("#")
        if len(s) in (6, 8) and all(c in "0123456789abcdefABCDEF" for c in s):
            vals = [int(s[i:i + 2], 16) / 255.0 for i in range(0, len(s), 2)]
            if len(vals) == 3:
                vals.append(1.0)
            return [round(((c / 12.92) if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4), 6) if idx < 3 else c for idx, c in enumerate(vals)]
    if isinstance(color, (list, tuple)) and len(color) in (3, 4):
        vals = [float(x) for x in color]
        if max(vals[:3]) > 1.0:
            vals[:3] = [x / 255.0 for x in vals[:3]]
        if len(vals) == 3:
            vals.append(1.0)
        return [max(0.0, min(1.0, v)) for v in vals]
    return list(default)


def _glb_assembly_bytes(parts: list[dict[str, Any]]) -> bytes:
    """Build a valid glTF 2.0 binary (.glb) from Z-up meshes (converts Z-up -> glTF Y-up)."""
    if not parts:
        raise ValueError("No parts provided for GLB export")
    bin_chunks: list[bytes] = []
    bin_offset = 0
    buffer_views: list[dict[str, Any]] = []
    accessors: list[dict[str, Any]] = []
    materials: list[dict[str, Any]] = []
    meshes: list[dict[str, Any]] = []
    nodes: list[dict[str, Any]] = []

    def _append_bin(raw: bytes) -> tuple[int, int]:
        nonlocal bin_offset
        off = bin_offset
        pad = (-len(raw)) % 4
        if pad:
            raw = raw + (b"\x00" * pad)
        bin_chunks.append(raw)
        bin_offset += len(raw)
        return off, len(raw) - pad

    for idx, part in enumerate(parts):
        pts = np.asarray(part["points"], dtype=np.float64)
        faces = np.asarray(part["faces"], dtype=np.int64)
        # Convert Z-up (x, y, z) -> glTF Y-up (x, z, -y) (det=+1, preserves winding)
        pts_y = np.column_stack([pts[:, 0], pts[:, 2], -pts[:, 1]]).astype(np.float32)
        v0 = pts_y[faces[:, 0]]
        v1 = pts_y[faces[:, 1]]
        v2 = pts_y[faces[:, 2]]
        fn = np.cross(v1 - v0, v2 - v0)
        vn = np.zeros_like(pts_y, dtype=np.float32)
        np.add.at(vn, faces[:, 0], fn)
        np.add.at(vn, faces[:, 1], fn)
        np.add.at(vn, faces[:, 2], fn)
        lens = np.linalg.norm(vn, axis=1, keepdims=True)
        vn_safe = np.zeros_like(vn)
        vn_safe[:, 1] = 1.0
        vn = np.divide(vn, lens, out=vn_safe, where=lens > 1e-12).astype(np.float32)

        pos_raw = np.ascontiguousarray(pts_y, dtype="<f4").tobytes()
        norm_raw = np.ascontiguousarray(vn, dtype="<f4").tobytes()
        use_u16 = len(pts_y) < 65536
        idx_raw = np.ascontiguousarray(faces.ravel(), dtype="<u2" if use_u16 else "<u4").tobytes()

        pos_off, pos_len = _append_bin(pos_raw)
        norm_off, norm_len = _append_bin(norm_raw)
        idx_off, idx_len = _append_bin(idx_raw)

        bv_pos = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": pos_off, "byteLength": pos_len, "target": 34962})
        bv_norm = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": norm_off, "byteLength": norm_len, "target": 34962})
        bv_idx = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": idx_off, "byteLength": idx_len, "target": 34963})

        acc_pos = len(accessors)
        accessors.append({
            "bufferView": bv_pos,
            "componentType": 5126,
            "count": int(len(pts_y)),
            "type": "VEC3",
            "min": [float(x) for x in pts_y.min(axis=0)],
            "max": [float(x) for x in pts_y.max(axis=0)],
        })
        acc_norm = len(accessors)
        accessors.append({
            "bufferView": bv_norm,
            "componentType": 5126,
            "count": int(len(vn)),
            "type": "VEC3",
        })
        acc_idx = len(accessors)
        accessors.append({
            "bufferView": bv_idx,
            "componentType": 5123 if use_u16 else 5125,
            "count": int(faces.size),
            "type": "SCALAR",
        })

        mat_idx = len(materials)
        pname = str(part.get("name", f"part_{idx}"))
        rgba = _parse_rgba(part.get("color"))
        metallic = float(part.get("metallic", 0.35))
        roughness = float(part.get("roughness", 0.42))
        materials.append({
            "name": f"{pname}_mat",
            "pbrMetallicRoughness": {
                "baseColorFactor": rgba,
                "metallicFactor": metallic,
                "roughnessFactor": roughness,
            },
        })

        mesh_idx = len(meshes)
        meshes.append({
            "name": pname,
            "primitives": [{
                "attributes": {"POSITION": acc_pos, "NORMAL": acc_norm},
                "indices": acc_idx,
                "material": mat_idx,
            }],
        })
        nodes.append({"name": pname, "mesh": mesh_idx})

    gltf = {
        "asset": {"version": "2.0", "generator": "unified-cad"},
        "scene": 0,
        "scenes": [{"nodes": list(range(len(nodes)))}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": materials,
        "accessors": accessors,
        "bufferViews": buffer_views,
        "buffers": [{"byteLength": bin_offset}],
    }
    json_bytes = json.dumps(gltf, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    jpad = (-len(json_bytes)) % 4
    if jpad:
        json_bytes += b" " * jpad
    bin_bytes = b"".join(bin_chunks)
    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_bytes)
    return (
        struct.pack("<III", 0x46546C67, 2, total_len)
        + struct.pack("<II", len(json_bytes), 0x4E4F534A)
        + json_bytes
        + struct.pack("<II", len(bin_bytes), 0x004E4942)
        + bin_bytes
    )


def _glb_bytes(
    points: np.ndarray,
    faces: np.ndarray,
    name: str = "model",
    color: Any = None,
    metallic: float = 0.35,
    roughness: float = 0.42,
) -> bytes:
    return _glb_assembly_bytes([{
        "name": name,
        "points": points,
        "faces": faces,
        "color": color,
        "metallic": metallic,
        "roughness": roughness,
    }])


def _png_preview_bytes(points: np.ndarray, faces: np.ndarray, size: int = 384) -> bytes:
    try:
        return mesh_ops.render_views(points, faces, size)
    except ValueError:
        return mesh_ops.render_views(points, faces, max(192, size // 2))


# ---------------------------------------------------------------------------
# Pure-In-Process Native manifold3d Primitives (Zero EXE / Zero WSL spawn!)
# ---------------------------------------------------------------------------

def _make_primitive(shape: str, dimensions: tuple[float, ...], segments: int = 64) -> md.Manifold:
    seg = max(4, int(segments))
    if shape == "box":
        sx, sy, sz = dimensions
        return md.Manifold.cube((sx, sy, sz), center=True)
    if shape == "cylinder":
        r, h = dimensions
        return md.Manifold.cylinder(h, r, r, seg, center=True)
    if shape == "cone":
        r0, r1, h = dimensions
        return md.Manifold.cylinder(h, r0, r1, seg, center=True)
    if shape == "pipe":
        ro, ri, h = dimensions
        return md.Manifold.cylinder(h, ro, ro, seg, center=True) - md.Manifold.cylinder(h + 2.0, ri, ri, seg, center=True)
    if shape == "sphere":
        (r,) = dimensions
        return md.Manifold.sphere(r, seg)
    if shape == "torus":
        major, minor = dimensions
        n_minor = max(8, seg // 2)
        ang = np.linspace(0.0, math.tau, n_minor, endpoint=False)
        prof = np.column_stack([major + minor * np.cos(ang), minor * np.sin(ang)])
        return md.CrossSection.even_odd([prof]).revolve(seg)
    raise ValueError(f"Unsupported primitive: {shape}")


def _check_solid(solid: md.Manifold) -> None:
    if solid.status() != md.Error.NoError or solid.is_empty():
        raise ValueError(f"Invalid manifold3d solid: status={solid.status()}")


def _export_component(name: str, fmt: str, solid: md.Manifold, **metadata) -> dict[str, Any]:
    _check_solid(solid)
    mesh = solid.to_mesh64()
    points = np.asarray(mesh.vert_properties[:, :3], dtype=np.float64)
    faces = np.asarray(mesh.tri_verts, dtype=np.int64)
    if fmt == "stl":
        raw = _binary_stl(points, faces)
    elif fmt == "3mf":
        raw = three_mf.package(points.astype(np.float32), faces)
    else:
        fmt = "obj"
        raw = _obj_bytes(points, faces, name=name)
    saved_path = _write_output(name, fmt, raw)
    lo, hi = points.min(axis=0), points.max(axis=0)
    return {
        "name": name,
        "path": saved_path,
        "format": fmt,
        "triangles": int(len(faces)),
        "vertices": int(len(points)),
        "volume": float(solid.volume()),
        "dimensions_xyz": [float(hi[i] - lo[i]) for i in range(3)],
        "bbox_min": lo.tolist(),
        "bbox_max": hi.tolist(),
        **metadata,
    }


def _encode_plate(solid: md.Manifold) -> tuple[dict[str, bytes], float]:
    _check_solid(solid)
    mesh = solid.to_mesh64()
    points = np.asarray(mesh.vert_properties[:, :3], dtype=np.float32).astype(np.float64)
    faces = np.asarray(mesh.tri_verts, dtype=np.int64)
    checked = md.Manifold(md.Mesh64(points, np.asarray(faces, dtype=np.uint64)))
    _check_solid(checked)
    return (
        {
            "stl": _binary_stl(points, faces),
            "3mf": three_mf.package(points, faces),
        },
        float(checked.volume()),
    )


class _LazyToolMap(dict):
    """Loads & registers each sculta tool module on first lookup instead of at server boot."""
    def __init__(self, registry: "_Registry") -> None:
        super().__init__()
        self._reg = registry
        self._loaded: set[str] = set()

    def _ensure(self, key: str) -> None:
        if key in self:
            return
        with _LAZY_LOCK:
            if key in self:
                return
            loaders = {
                "sculta_planetary_motion": ("planetary_motion", lambda: planetary_motion.register(self._reg, _write_output)),
                "sculta_slider_crank": ("slider_crank", lambda: slider_crank.register(self._reg, _write_output)),
                "sculta_four_bar": ("four_bar", lambda: four_bar.register(self._reg, _write_output)),
                "sculta_cam": ("radial_cam", lambda: radial_cam.register(self._reg, _write_output, _export_component)),
                "sculta_plate_drawing": ("plate_drawing", lambda: plate_drawing.register(self._reg, _write_output, _encode_plate, _current_out_dir)),
            }
            group, fn = loaders.get(key, ("mechanical", lambda: mechanical.register(self._reg, _make_primitive, _export_component)))
            if group not in self._loaded:
                fn()
                self._loaded.add(group)

    def __getitem__(self, key: str) -> Any:
        self._ensure(key)
        return super().__getitem__(key)

    def get(self, key: str, default: Any = None) -> Any:
        self._ensure(key)
        return super().get(key, default)


class _Registry:
    """Lightweight decorator adapter so we reuse all sculta modules without duplicating a single line."""
    def __init__(self) -> None:
        self.tools: _LazyToolMap = _LazyToolMap(self)

    def tool(self):
        def _wrap(fn):
            dict.__setitem__(self.tools, fn.__name__, fn)
            return fn
        return _wrap


_REG = _Registry()

# ---------------------------------------------------------------------------
# Pure-Python/NumPy Mesh Loading, Auto-Welding & Solid Audit (Zero Blender!)
# ---------------------------------------------------------------------------

def _edge_counts(triangles: np.ndarray, vertex_count: int) -> tuple[int, int, int]:
    keys = np.empty((3, len(triangles)), dtype=np.int64)
    for i in range(3):
        a, b = triangles[:, i], triangles[:, (i + 1) % 3]
        keys[i] = 2 * (np.minimum(a, b) * vertex_count + np.maximum(a, b)) + (a < b)
    keys = keys.ravel()
    keys.sort()
    direction = (keys & 1).astype(np.uint8)
    keys >>= 1
    starts = np.r_[0, np.flatnonzero(keys[1:] != keys[:-1]) + 1]
    counts = np.diff(np.r_[starts, len(keys)])
    pairs = starts[counts == 2]
    return (
        int(np.count_nonzero(counts == 1)),
        int(np.count_nonzero(counts > 2)),
        int(np.count_nonzero(direction[pairs] == direction[pairs + 1])),
    )


def _weld_vertices(points: np.ndarray, faces: np.ndarray, decimals: int = 6) -> tuple[np.ndarray, np.ndarray, int]:
    """Fast pure-NumPy weld that collapses split hard-edge vertices (e.g. from bob GLB/OBJ) without Blender."""
    orig_v = len(points)
    rounded = np.round(points, decimals=decimals)
    # Normalize -0.0 to 0.0 so exact keys match
    rounded[rounded == 0.0] = 0.0
    _, first_idx, inv = np.unique(rounded, axis=0, return_index=True, return_inverse=True)
    # Keep deterministic first exact coordinate for each cluster
    new_pts = points[first_idx]
    new_faces = inv.reshape(-1)[faces]
    # Remove ONLY topologically degenerate triangles (repeated vertex index);
    # keep collinear sliver stitch triangles so bob's watertight T-junctions stay closed!
    valid = (
        (new_faces[:, 0] != new_faces[:, 1])
        & (new_faces[:, 1] != new_faces[:, 2])
        & (new_faces[:, 2] != new_faces[:, 0])
    )
    new_faces = new_faces[valid]
    # Boundary guard: if boundary edges remain (e.g. vertices straddling a half-ULP rounding grid),
    # merge ONLY boundary-incident vertices within 2 * 10^-decimals (never collapsing >= 0.01 mm clearances).
    if len(new_faces) > 0:
        boundary, _, _ = _edge_counts(new_faces, len(new_pts))
        if boundary > 0:
            n_v = len(new_pts)
            keys = np.empty((3, len(new_faces)), dtype=np.int64)
            v_a = np.empty((3, len(new_faces)), dtype=np.int64)
            v_b = np.empty((3, len(new_faces)), dtype=np.int64)
            for i in range(3):
                a, b = new_faces[:, i], new_faces[:, (i + 1) % 3]
                lo_e, hi_e = np.minimum(a, b), np.maximum(a, b)
                keys[i] = lo_e * n_v + hi_e
                v_a[i], v_b[i] = lo_e, hi_e
            flat_k = keys.ravel()
            order = np.argsort(flat_k)
            sk = flat_k[order]
            starts = np.r_[0, np.flatnonzero(sk[1:] != sk[:-1]) + 1]
            counts = np.diff(np.r_[starts, len(sk)])
            b_idx = order[starts[counts == 1]]
            b_verts = np.unique(np.r_[v_a.ravel()[b_idx], v_b.ravel()[b_idx]])
            if len(b_verts) > 1:
                tol = 2.0 * (10.0 ** (-decimals))
                b_coords = new_pts[b_verts]
                remap = np.arange(n_v, dtype=np.int64)

                def _find_root(x: int) -> int:
                    r = x
                    while remap[r] != r:
                        r = remap[r]
                    while remap[x] != r:
                        nxt = remap[x]
                        remap[x] = r
                        x = nxt
                    return r

                if len(b_verts) <= 512:
                    d2 = np.sum((b_coords[:, None, :] - b_coords[None, :, :]) ** 2, axis=2)
                    close = np.argwhere((d2 <= tol * tol) & (np.arange(len(b_verts))[:, None] > np.arange(len(b_verts))[None, :]))
                    for i_b, j_b in close:
                        ri = _find_root(int(b_verts[i_b]))
                        rj = _find_root(int(b_verts[j_b]))
                        if ri != rj:
                            remap[max(ri, rj)] = min(ri, rj)
                else:
                    half = 0.5 * (10.0 ** (-decimals))
                    sr = np.round(b_coords + half, decimals=decimals)
                    sr[sr == 0.0] = 0.0
                    _, b_first, b_inv = np.unique(sr, axis=0, return_index=True, return_inverse=True)
                    for idx_b, grp in enumerate(b_inv):
                        ri = _find_root(int(b_verts[idx_b]))
                        rj = _find_root(int(b_verts[b_first[grp]]))
                        if ri != rj:
                            remap[max(ri, rj)] = min(ri, rj)

                for vb in b_verts:
                    _find_root(int(vb))
                new_faces = remap[new_faces]
                valid = (
                    (new_faces[:, 0] != new_faces[:, 1])
                    & (new_faces[:, 1] != new_faces[:, 2])
                    & (new_faces[:, 2] != new_faces[:, 0])
                )
                new_faces = new_faces[valid]
                if len(new_faces) > 0:
                    used, compact_inv = np.unique(new_faces, return_inverse=True)
                    new_pts = new_pts[used]
                    new_faces = compact_inv.reshape(-1, 3)
    # Deduplicate exact identical triangle index sets
    if len(new_faces) > 0:
        _, tri_idx = np.unique(np.sort(new_faces, axis=1), axis=0, return_index=True)
        new_faces = new_faces[np.sort(tri_idx)]
    return new_pts.astype(np.float64), new_faces.astype(np.int64), orig_v - len(new_pts)


def _load_obj(path: Path) -> tuple[np.ndarray, np.ndarray]:
    verts = []
    faces = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("v "):
                parts = line.split()
                if len(parts) >= 4:
                    verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
            elif line.startswith("f "):
                raw_idx = []
                for tok in line.split()[1:]:
                    idx_s = tok.split("/")[0]
                    if idx_s:
                        idx = int(idx_s)
                        raw_idx.append(idx - 1 if idx > 0 else len(verts) + idx)
                for i in range(1, len(raw_idx) - 1):
                    faces.append((raw_idx[0], raw_idx[i], raw_idx[i + 1]))
    if not verts or not faces:
        raise ValueError(f"Empty OBJ: {path}")
    return np.asarray(verts, dtype=np.float64), np.asarray(faces, dtype=np.int64)


def _load_stl(path: Path) -> tuple[np.ndarray, np.ndarray]:
    fsize = path.stat().st_size
    with open(path, "rb") as f:
        head = f.read(84)
        if len(head) >= 84:
            n_bin = struct.unpack_from("<I", head, 80)[0]
            if 84 + 50 * n_bin == fsize:
                raw = f.read(50 * n_bin)
                dt = np.dtype([("n", "<3f4"), ("v0", "<3f4"), ("v1", "<3f4"), ("v2", "<3f4"), ("attr", "<u2")])
                arr = np.frombuffer(raw, dtype=dt, count=n_bin)
                pts = np.empty((n_bin * 3, 3), dtype=np.float64)
                pts[0::3] = arr["v0"]
                pts[1::3] = arr["v1"]
                pts[2::3] = arr["v2"]
                faces = np.arange(n_bin * 3, dtype=np.int64).reshape(-1, 3)
                return pts, faces
    import trimesh
    m = trimesh.load(str(path), force="mesh", process=False)
    return np.asarray(m.vertices, dtype=np.float64), np.asarray(m.faces, dtype=np.int64)


def _load_any_mesh(path: Path, *, weld: bool = True, scale: float = 1.0) -> tuple[np.ndarray, np.ndarray, int]:
    ext = path.suffix.lower()
    if ext == ".obj":
        pts, faces = _load_obj(path)
    elif ext == ".stl":
        pts, faces = _load_stl(path)
    elif ext == ".3mf":
        pts, faces, _ = three_mf.unpack(str(path))
    elif ext in (".glb", ".gltf"):
        import trimesh
        loaded = trimesh.load(str(path), force="mesh", process=False)
        pts = np.asarray(loaded.vertices, dtype=np.float64)
        # Normalize glTF Y-up coordinates (x, y, z) -> Z-up (x, -z, y) (det=+1)
        if len(pts) > 0:
            pts = np.column_stack([pts[:, 0], -pts[:, 2], pts[:, 1]])
        faces = np.asarray(loaded.faces, dtype=np.int64)
    else:
        raise ValueError(f"Unsupported mesh extension: {ext}")
    if abs(scale - 1.0) > 1e-9:
        pts = pts * scale
    welded = 0
    if weld:
        pts, faces, welded = _weld_vertices(pts, faces, decimals=6)
    return pts, faces, welded


def _audit_arrays(points: np.ndarray, faces: np.ndarray, welded_removed: int = 0) -> dict[str, Any]:
    a, b, c = points[faces].transpose(1, 0, 2)
    sliver_tris = int(np.count_nonzero(np.linalg.norm(np.cross(b - a, c - a), axis=1) <= 1e-12))
    boundary, non_manifold, winding_conflicts = _edge_counts(faces, len(points))
    lo, hi = points.min(axis=0), points.max(axis=0)
    dims = (hi - lo).tolist()
    topo_ok = (boundary == 0 and non_manifold == 0 and winding_conflicts == 0)
    volume = None
    manifold_ok = False
    manifold_status = None
    try:
        solid = md.Manifold(md.Mesh64(points, np.asarray(faces, dtype=np.uint64)))
        manifold_ok = (solid.status() == md.Error.NoError and not solid.is_empty())
        manifold_status = str(solid.status())
        if manifold_ok:
            v = float(solid.volume())
            if v < 0:
                manifold_ok = False
                manifold_status = "NegativeVolume"
            else:
                volume = v if topo_ok else None
    except Exception as exc:
        manifold_status = f"error:{exc}"
    return {
        "solid_check_passed": bool(topo_ok and manifold_ok),
        "watertight": boundary == 0 and non_manifold == 0,
        "boundary_edges": boundary,
        "non_manifold_edges": non_manifold,
        "winding_conflicts": winding_conflicts,
        "sliver_stitch_triangles": sliver_tris,
        "welded_duplicate_verts": welded_removed,
        "vertices": int(len(points)),
        "triangles": int(len(faces)),
        "volume": round(volume, 6) if volume is not None else None,
        "bbox_min": [round(float(x), 5) for x in lo],
        "bbox_max": [round(float(x), 5) for x in hi],
        "dimensions_xyz": [round(float(x), 5) for x in dims],
        "manifold_status": manifold_status,
    }


def _slice_section(points: np.ndarray, faces: np.ndarray, axis: str, offset: float, fmt: str) -> tuple[dict[str, Any], bytes]:
    order = {"x": (1, 2, 0), "y": (2, 0, 1), "z": (0, 1, 2)}[axis]
    solid = md.Manifold(md.Mesh64(points[:, order], np.asarray(faces, dtype=np.uint64)))
    if solid.status() != md.Error.NoError or solid.is_empty():
        raise ValueError(f"Mesh is not a valid closed manifold for sectioning: {solid.status()}")
    bounds = solid.bounding_box()
    if not (bounds[2] < offset < bounds[5]):
        raise ValueError(f"Section offset {offset} outside {axis} range ({bounds[2]:.4f}, {bounds[5]:.4f})")
    sec = solid.slice(offset)
    area = float(sec.area())
    loops = [np.asarray(loop, dtype=np.float64) for loop in sec.to_polygons()]
    if not loops or not math.isfinite(area) or area <= 0:
        raise ValueError(f"Section plane {axis}={offset} missed solid")
    extents, perimeter, raw_bytes = section_export.section_bytes(loops, fmt)
    meta = {
        "axis": axis,
        "offset": offset,
        "format": fmt,
        "area": round(area, 5),
        "perimeter": round(perimeter, 5),
        "contours": len(loops),
        "extents_2d": [round(e, 5) for e in extents],
    }
    return meta, raw_bytes


# ---------------------------------------------------------------------------
# bob CLI & bob-live Helpers (UTF-8 No-BOM + Auto --scene)
# ---------------------------------------------------------------------------

def _bob_env() -> dict[str, str]:
    env = os.environ.copy()
    if BOB_CMD:
        env.setdefault("BOB", BOB_CMD)
    env.setdefault("PYTHONUTF8", "1")
    return env


def _bob_variant_val(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return repr(val)
    if isinstance(val, (tuple, list)):
        return "(" + ", ".join(_bob_variant_val(x) for x in val) + ")"
    return json.dumps(str(val))


def _run_bob_eval(
    pipe_path: Path,
    *,
    cwd: Path,
    outs: list[Path] | None = None,
    render_out: Path | None = None,
    scene: bool = True,
    visibility: bool = True,
    preview: bool = False,
    render_size: str | None = None,
    spp: int | None = None,
    frames: int | None = None,
    fps: int | None = None,
    variants: list[dict[str, Any]] | None = None,
    out_dir: Path | None = None,
    batch_exts: list[str] | None = None,
    timeout: int = 120,
) -> tuple[list[dict[str, Any]], int, str]:
    if not BOB_CMD:
        return [], 127, "bob_cli_not_found: install bob or set MODELING_BOB_BIN; native manifold3d (cad_part) & build123d (occt_cad_runner.py) work without bob"
    argv = [BOB_CMD, "eval", "--json"]
    if scene:
        argv.append("--scene")
    if visibility:
        argv.append("--visibility")
    if preview:
        argv.append("--preview")
    if render_size:
        argv += ["--size", render_size]
    if spp:
        argv += ["--spp", str(int(spp))]
    if frames and frames > 1:
        argv += ["--frames", str(int(frames))]
    if fps:
        argv += ["--fps", str(int(fps))]
    if render_out:
        argv += ["--render", str(render_out)]
    if outs:
        for o in outs:
            argv += ["--out", str(o)]
    if variants and out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
        argv += ["--out-dir", str(out_dir)]
        for ext in (batch_exts or ["glb"]):
            argv += ["--ext", ext.lstrip(".")]
        for v in variants:
            expr = ";".join(f"{k}={_bob_variant_val(val)}" for k, val in v.items())
            argv += ["--variant", expr]
    argv.append(str(pipe_path))

    proc = subprocess.run(
        argv,
        cwd=str(cwd),
        env=_bob_env(),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=_NO_WINDOW,
    )
    records = []
    for line in (proc.stdout or "").splitlines():
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                records.append(json.loads(s))
            except Exception:
                continue
    return records, proc.returncode, (proc.stderr or "").strip()


def _run_gen_asset(archetype: str, params: dict[str, Any], out_pipe: Path) -> dict[str, Any]:
    """Run gen_asset.py cleanly in-process (~1.5 ms, zero subprocess overhead!)."""
    t0 = time.perf_counter()
    if str(SKILL_SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SKILL_SCRIPTS_DIR))
    import importlib
    gen_mod = importlib.import_module("gen_asset")
    p_dict = dict(params or {})
    if archetype == "sword":
        code = gen_mod.gen_sword(
            style=p_dict.get("style", "han_jian"),
            length=float(p_dict.get("length", 1.0)),
            with_tassel=not bool(p_dict.get("no_tassel", False)),
            with_stand=not bool(p_dict.get("no_stand", False)),
        )
    elif archetype == "stand":
        code = gen_mod.gen_stand(
            phone_w=float(p_dict.get("phone_w", 74.0)),
            phone_t=float(p_dict.get("phone_t", 11.0)),
            angle=float(p_dict.get("angle", 68.0)),
            wall=float(p_dict.get("wall", 3.2)),
        )
    elif archetype == "box_enclosure":
        code = gen_mod.gen_box_enclosure(
            w=float(p_dict.get("w", 100.0)),
            d=float(p_dict.get("d", 70.0)),
            h=float(p_dict.get("h", 40.0)),
            wall=float(p_dict.get("wall", 3.0)),
            lid=not bool(p_dict.get("no_lid", False)),
        )
    elif archetype == "gear_demo":
        code = gen_mod.gen_gear_demo(
            z1=int(p_dict.get("z1", 16)),
            z2=int(p_dict.get("z2", 24)),
            mod=float(p_dict.get("mod", 0.008)),
            h=float(p_dict.get("h", 0.015)),
            frames=int(p_dict.get("frames", 24)),
        )
    elif archetype == "crystal":
        code = gen_mod.gen_crystal(ctype=p_dict.get("type", p_dict.get("ctype", "nacl")), a=float(p_dict.get("a", 0.28)))
    elif archetype == "floorplan":
        code = gen_mod.gen_floorplan(
            w=float(p_dict.get("w", 8.0)),
            d=float(p_dict.get("d", 6.0)),
            h=float(p_dict.get("h", 1.8)),
            wall=float(p_dict.get("wall", 0.2)),
        )
    elif archetype == "room_fit":
        code = gen_mod.gen_room_fit(
            room_w=float(p_dict.get("room_w", 3.0)),
            room_d=float(p_dict.get("room_d", 2.5)),
            desk_w=float(p_dict.get("desk_w", 1.2)),
            desk_d=float(p_dict.get("desk_d", 0.6)),
            chair_depth=float(p_dict.get("chair_depth", 0.55)),
        )
    elif archetype == "exploded_stack":
        code = gen_mod.gen_exploded_stack(explode=float(p_dict.get("explode", 0.0)), r=float(p_dict.get("r", 0.035)))
    else:
        raise ValueError(f"Unknown gen_asset archetype: {archetype}")
    out_path = gen_mod._write_pipe(str(out_pipe), code)
    return {"archetype": archetype, "out": out_path, "bytes": Path(out_path).stat().st_size, "gen_ms": round((time.perf_counter() - t0) * 1000.0, 2)}


def _get_qa_gate_module():
    global _QA_GATE_MOD
    if str(SKILL_SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SKILL_SCRIPTS_DIR))
    if _QA_GATE_MOD is None:
        _QA_GATE_MOD = importlib.import_module("qa_gate")
    elif not hasattr(_QA_GATE_MOD, "check_paths"):
        _QA_GATE_MOD = importlib.reload(_QA_GATE_MOD)
    return _QA_GATE_MOD


def _run_qa_check(paths: list[str]) -> dict[str, Any]:
    qa_exts = {".glb", ".3mf", ".stl", ".obj", ".fbx", ".mp4", ".gif", ".png", ".svg", ".dxf", ".pdf"}
    try:
        qa_mod = _get_qa_gate_module()
        supported = set(getattr(qa_mod, "SUPPORTED_EXTS", qa_exts))
        check_fn = getattr(qa_mod, "check_paths", None)
        if callable(check_fn):
            existing = [p for p in paths if Path(p).exists() and Path(p).suffix.lower() in (qa_exts & supported)]
            if not existing:
                return {"skipped": True, "reason": "no_binary_artifacts"}
            return check_fn(existing, allow_edge_crop=True)
    except Exception:
        pass

    # Fallback subprocess if check_paths is unavailable
    if not QA_GATE_PY.exists():
        return {"skipped": True, "reason": "qa_gate_not_found"}
    py = sys.executable
    legacy_exts = {".glb", ".3mf", ".stl", ".obj", ".fbx", ".mp4", ".gif", ".png"}
    existing = [p for p in paths if Path(p).exists() and Path(p).suffix.lower() in legacy_exts]
    if not existing:
        return {"skipped": True, "reason": "no_binary_artifacts"}
    proc = subprocess.run(
        [py, str(QA_GATE_PY), "check", "--allow-edge-crop", *existing],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        creationflags=_NO_WINDOW,
    )
    try:
        return json.loads(proc.stdout)
    except Exception:
        return {"rc": proc.returncode, "raw": (proc.stdout or proc.stderr)[:400]}


def _preview_state(url: str) -> dict[str, Any]:
    u = urlsplit(url)
    conn = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
    try:
        conn.request("GET", "/state" + (f"?{u.query}" if u.query else ""))
        return json.loads(conn.getresponse().read())
    finally:
        conn.close()


def _terminate_proc(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        if proc.stdin:
            proc.stdin.close()
        proc.wait(3)
    except Exception:
        try:
            proc.terminate()
            proc.wait(2)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


def _close_preview(full: str) -> bool:
    item = _PREVIEWS.pop(full, None)
    if not item:
        return False
    proc, _ = item
    if proc.poll() is not None:
        return False
    _terminate_proc(proc)
    return True


def _cleanup_all_previews() -> None:
    with _PREVIEWS_LOCK:
        for full in list(_PREVIEWS.keys()):
            _close_preview(full)


atexit.register(_cleanup_all_previews)


# ---------------------------------------------------------------------------
# FastMCP Server & 5 Unified Power Tools
# ---------------------------------------------------------------------------

server = FastMCP(
    "UnifiedCAD",
    instructions=(
        "Unified CAD & 3D engine combining bob (fast DSL, live_preview, GIF, animated GLB) "
        "and sculta (native Windows manifold3d gears/bearings/fasteners/flanges, watertight audit, "
        "interference check, 3MF, SVG/DXF sections, A3 plate drawings, kinematics). "
        "All paths may be arbitrary absolute paths (no copy directory restriction)."
    ),
)


@server.tool()
def cad_build(
    out_dir: str,
    name: str = "model",
    script: str | None = None,
    script_path: str | None = None,
    archetype: str | None = None,
    params: dict[str, Any] | None = None,
    cad_part: dict[str, Any] | None = None,
    exports: list[str] | None = None,
    variants: list[dict[str, Any]] | None = None,
    scene: bool = True,
    visibility: bool = True,
    audit: bool = False,
    repair: bool = False,
    unit_scale: float | None = None,
    sections: list[dict[str, Any]] | None = None,
    render_size: str | None = None,
    spp: int | None = None,
    frames: int | None = None,
    fps: int | None = None,
    preview: bool = False,
    qa_check: bool = True,
) -> dict[str, Any]:
    """One-shot parametric build, weld, watertight audit, cross-section & multi-format export.

    Provide exactly ONE geometry source:
      - script / script_path: bob-pipe DSL (auto UTF-8 no-BOM, auto --scene)
      - archetype (+params): zero-token gen_asset.py template (sword|stand|box_enclosure|gear_demo|crystal|floorplan|room_fit|exploded_stack)
      - cad_part: native Windows manifold3d standard part dict, e.g. {"kind": "gear", "teeth": 20, "module": 2, "width": 8}
                  (kinds: gear|fastener|flange|coupling|spring|bearing|planetary|box|cylinder|cone|pipe|sphere|torus)
    exports subset: ["pipe", "glb", "obj", "stl", "3mf", "png", "gif"]
    sections example: [{"axis": "x", "offset": 17.0, "format": "svg", "name": "sec_A"}]
    """
    t0 = time.perf_counter()
    target_dir = Path(out_dir).resolve() if out_dir else DEFAULT_WORK_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    _, out_token = _set_out_dir(target_dir)
    want_exports = [e.lower().lstrip(".") for e in (exports or [])]
    files_written: list[str] = []
    warnings: list[str] = []
    result: dict[str, Any] = {"ok": True, "name": name, "out_dir": str(target_dir), "files": files_written, "warnings": warnings}

    try:
        # --- Source Path A: Native Windows manifold3d CAD part (zero WSL spawn!) ---
        if cad_part is not None:
            spec = dict(cad_part)
            kind = str(spec.pop("kind")).lower()
            part_color = spec.pop("color", None)
            part_metallic = float(spec.pop("metallic", 0.35))
            part_roughness = float(spec.pop("roughness", 0.42))
            eff_scale = float(unit_scale) if unit_scale is not None else 1.0
            result["engine"] = "sculta_native_manifold3d"
            mesh_pts: np.ndarray | None = None
            mesh_faces: np.ndarray | None = None
            welded_verts = 0

            if kind in ("box", "cylinder", "cone", "pipe", "sphere", "torus"):
                dims = tuple(float(v) for v in spec.pop("dimensions"))
                segs = int(spec.pop("segments", 64))
                solid = _make_primitive(kind, dims, segs)
                _check_solid(solid)
                mesh = solid.to_mesh64()
                mesh_pts = np.asarray(mesh.vert_properties[:, :3], dtype=np.float64)
                mesh_faces = np.asarray(mesh.tri_verts, dtype=np.int64)
                if abs(eff_scale - 1.0) > 1e-9:
                    mesh_pts = mesh_pts * eff_scale
                    result["applied_unit_scale"] = eff_scale
                target_fmts = [f for f in want_exports if f in ("stl", "3mf", "obj", "glb", "png")] or ["obj"]
                for fmt in target_fmts:
                    if fmt == "stl":
                        raw = _binary_stl(mesh_pts, mesh_faces)
                    elif fmt == "3mf":
                        raw = three_mf.package(mesh_pts.astype(np.float32), mesh_faces)
                    elif fmt == "glb":
                        raw = _glb_bytes(mesh_pts, mesh_faces, name=name, color=part_color, metallic=part_metallic, roughness=part_roughness)
                    elif fmt == "png":
                        raw = _png_preview_bytes(mesh_pts, mesh_faces, 384)
                    else:
                        raw = _obj_bytes(mesh_pts, mesh_faces, name=name)
                    files_written.append(_write_named_file(target_dir, f"{name}.{fmt}", raw))
                lo, hi = mesh_pts.min(axis=0), mesh_pts.max(axis=0)
                result["cad_info"] = {
                    "name": name,
                    "path": files_written[0],
                    "format": target_fmts[0],
                    "triangles": int(len(mesh_faces)),
                    "vertices": int(len(mesh_pts)),
                    "volume": float(solid.volume()) * (eff_scale ** 3),
                    "dimensions_xyz": [float(hi[i] - lo[i]) for i in range(3)],
                    "bbox_min": lo.tolist(),
                    "bbox_max": hi.tolist(),
                }
            elif kind == "planetary":
                fn = _REG.tools["sculta_planetary"]
                with _OUT_LOCK:
                    _, lock_tok = _set_out_dir(target_dir)
                    try:
                        info = fn(**spec)
                    finally:
                        _ACTIVE_OUT_DIR.reset(lock_tok)
                result["cad_info"] = info
                models = info["models"]
                fname_to_role = {Path(m["path"]).name: role for role, m in models.items()}
                role_data: dict[str, tuple[np.ndarray, np.ndarray, int, md.Manifold]] = {}
                for role, m in models.items():
                    rp = Path(m["path"])
                    r_pts, r_faces, r_welded = _load_any_mesh(rp, weld=True, scale=eff_scale)
                    r_solid = md.Manifold(md.Mesh64(r_pts, np.asarray(r_faces, dtype=np.uint64)))
                    role_data[role] = (r_pts, r_faces, r_welded, r_solid)
                if abs(eff_scale - 1.0) > 1e-9:
                    result["applied_unit_scale"] = eff_scale

                placed_solids: dict[str, Any] = {}
                glb_parts: list[dict[str, Any]] = []
                comb_pts_list: list[np.ndarray] = []
                comb_faces_list: list[np.ndarray] = []
                v_offset = 0
                role_colors = {"sun": "#ffc36a", "ring": "#849ab5", "planet": "#52ddca"}
                for p in info["parts"]:
                    role = fname_to_role[p["filename"]]
                    r_solid = role_data[role][3]
                    rot = tuple(float(x) for x in p.get("rotate_deg", (0, 0, 0)))
                    off = tuple(float(x) * eff_scale for x in p.get("offset", (0, 0, 0)))
                    moved = r_solid
                    if any(abs(a) > 1e-9 for a in rot):
                        moved = moved.rotate(rot)
                    if any(abs(a) > 1e-9 for a in off):
                        moved = moved.translate(off)
                    placed_solids[p["name"]] = {
                        "solid": moved,
                        "bounds": np.asarray(moved.bounding_box()).reshape(2, 3),
                    }
                    mm = moved.to_mesh64()
                    mp = np.asarray(mm.vert_properties[:, :3], dtype=np.float64)
                    mf = np.asarray(mm.tri_verts, dtype=np.int64)
                    glb_parts.append({
                        "name": p["name"],
                        "points": mp,
                        "faces": mf,
                        "color": part_color if part_color is not None else role_colors.get(role),
                        "metallic": part_metallic,
                        "roughness": part_roughness,
                    })
                    comb_pts_list.append(mp)
                    comb_faces_list.append(mf + v_offset)
                    v_offset += len(mp)

                mesh_pts = np.vstack(comb_pts_list)
                mesh_faces = np.vstack(comb_faces_list)

                keep_obj = (not want_exports) or ("obj" in want_exports)
                for role, m in models.items():
                    mp_path = Path(m["path"])
                    if keep_obj:
                        if abs(eff_scale - 1.0) > 1e-9:
                            mp_path.write_bytes(_obj_bytes(role_data[role][0], role_data[role][1], role))
                        files_written.append(str(mp_path.resolve()))
                    else:
                        mp_path.unlink(missing_ok=True)
                if "glb" in want_exports:
                    files_written.append(_write_named_file(target_dir, f"{name}.glb", _glb_assembly_bytes(glb_parts)))
                if "3mf" in want_exports:
                    files_written.append(_write_named_file(target_dir, f"{name}.3mf", three_mf.package(mesh_pts.astype(np.float32), mesh_faces)))
                if "stl" in want_exports:
                    files_written.append(_write_named_file(target_dir, f"{name}.stl", _binary_stl(mesh_pts, mesh_faces)))
                if "png" in want_exports:
                    files_written.append(_write_named_file(target_dir, f"{name}.png", _png_preview_bytes(mesh_pts, mesh_faces, 384)))

                if audit:
                    per_part = {
                        role: _audit_arrays(r_pts, r_faces, r_welded)
                        for role, (r_pts, r_faces, r_welded, _) in role_data.items()
                    }
                    pair_checks = assembly.check_pairs(placed_solids, 1e-6)
                    parts_ok = all(v["solid_check_passed"] for v in per_part.values())
                    interfering = any(r["status"] == "interference" for r in pair_checks)
                    result["audit"] = {
                        "solid_check_passed": bool(parts_ok and not interfering),
                        "per_part": per_part,
                        "pair_checks": pair_checks,
                    }
                    if not result["audit"]["solid_check_passed"]:
                        result["ok"] = False
                if sections:
                    sec_list = []
                    for idx, sc in enumerate(sections):
                        ax = str(sc.get("axis", "z")).lower()
                        off = float(sc.get("offset", 0.0))
                        sfmt = str(sc.get("format", "svg")).lower()
                        sname = sc.get("name", f"{name}_sec_{ax}{idx}")
                        meta, raw = _slice_section(mesh_pts, mesh_faces, ax, off, sfmt)
                        sp = _write_named_file(target_dir, f"{sname}.{sfmt}", raw)
                        meta["path"] = sp
                        sec_list.append(meta)
                        files_written.append(sp)
                    result["sections"] = sec_list

                if qa_check and files_written:
                    qa_res = _run_qa_check(files_written)
                    result["qa"] = qa_res
                    if qa_res.get("overall_passed") is False:
                        result["ok"] = False
                result["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
                return result
            elif kind in ("gear", "fastener", "flange", "coupling", "spring", "bearing", "cam"):
                fn = _REG.tools[f"sculta_{kind}"]
                with _OUT_LOCK:
                    _, lock_tok = _set_out_dir(target_dir)
                    try:
                        if kind == "cam":
                            spec.setdefault("video", False)
                            spec.setdefault("export_csv", False)
                            spec.setdefault("mesh", "obj")
                            info = fn(**spec)
                            temp_mesh_path = Path(info["model"]["path"])
                        else:
                            if "format" not in spec:
                                spec["format"] = "stl" if ("stl" in want_exports and "obj" not in want_exports) else "obj"
                            info = fn(**spec)
                            temp_mesh_path = Path(info["path"])
                    finally:
                        _ACTIVE_OUT_DIR.reset(lock_tok)
                result["cad_info"] = info
                mesh_pts, mesh_faces, welded_verts = _load_any_mesh(temp_mesh_path, weld=True, scale=eff_scale)
                if abs(eff_scale - 1.0) > 1e-9:
                    result["applied_unit_scale"] = eff_scale
                temp_ext = temp_mesh_path.suffix.lower().lstrip(".")
                target_fmts = [f for f in want_exports if f in ("stl", "3mf", "obj", "glb", "png")] or [temp_ext]

                kept_temp = False
                for fmt in target_fmts:
                    if fmt == temp_ext and abs(eff_scale - 1.0) <= 1e-9:
                        files_written.append(str(temp_mesh_path.resolve()))
                        kept_temp = True
                    elif fmt == "3mf":
                        files_written.append(_write_named_file(target_dir, f"{name}.3mf", three_mf.package(mesh_pts.astype(np.float32), mesh_faces)))
                    elif fmt == "stl":
                        files_written.append(_write_named_file(target_dir, f"{name}.stl", _binary_stl(mesh_pts, mesh_faces)))
                    elif fmt == "obj":
                        files_written.append(_write_named_file(target_dir, f"{name}.obj", _obj_bytes(mesh_pts, mesh_faces, name)))
                    elif fmt == "glb":
                        files_written.append(_write_named_file(target_dir, f"{name}.glb", _glb_bytes(mesh_pts, mesh_faces, name=name, color=part_color, metallic=part_metallic, roughness=part_roughness)))
                    elif fmt == "png":
                        files_written.append(_write_named_file(target_dir, f"{name}.png", _png_preview_bytes(mesh_pts, mesh_faces, 384)))

                if not kept_temp:
                    temp_mesh_path.unlink(missing_ok=True)
                    if files_written and isinstance(info, dict) and "path" in info:
                        info["path"] = files_written[0]
            else:
                raise ValueError(f"Unknown cad_part kind: {kind}")

            if audit and mesh_pts is not None and mesh_faces is not None:
                aud = _audit_arrays(mesh_pts, mesh_faces, welded_verts)
                result["audit"] = aud
                if not aud["solid_check_passed"]:
                    result["ok"] = False
            if sections and mesh_pts is not None and mesh_faces is not None:
                sec_list = []
                for idx, sc in enumerate(sections):
                    ax = str(sc.get("axis", "z")).lower()
                    off = float(sc.get("offset", 0.0))
                    sfmt = str(sc.get("format", "svg")).lower()
                    sname = sc.get("name", f"{name}_sec_{ax}{idx}")
                    meta, raw = _slice_section(mesh_pts, mesh_faces, ax, off, sfmt)
                    sp = _write_named_file(target_dir, f"{sname}.{sfmt}", raw)
                    meta["path"] = sp
                    sec_list.append(meta)
                    files_written.append(sp)
                result["sections"] = sec_list

            if qa_check and files_written:
                qa_res = _run_qa_check(files_written)
                result["qa"] = qa_res
                if qa_res.get("overall_passed") is False:
                    result["ok"] = False
            result["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
            return result

        # --- Source Path B: bob DSL / gen_asset archetype (+ optional in-process weld/audit/section/3MF) ---
        result["engine"] = "bob+sculta_unified"
        pipe_file = target_dir / f"{name}.pipe"
        if archetype:
            gen_info = _run_gen_asset(archetype, params or {}, pipe_file)
            result["generated"] = gen_info
            files_written.append(str(pipe_file))
        elif script is not None:
            pipe_file.write_text(script.lstrip("\ufeff"), encoding="utf-8", newline="\n")
            files_written.append(str(pipe_file))
        elif script_path:
            src = Path(script_path).resolve()
            if not src.exists():
                raise FileNotFoundError(f"script_path not found: {src}")
            pipe_file = src
        else:
            raise ValueError("Provide one of: script, script_path, archetype, or cad_part")

        pipe_src = pipe_file.read_text(encoding="utf-8", errors="replace") if pipe_file.exists() else ""
        src_no_comments = re.sub(r"#[^\n]*", "", pipe_src)
        declares_mm = bool(re.search(r'^\s*units\s*\(\s*["\']mm["\']\s*\)', src_no_comments, re.M))

        # Separate bob-native exports vs post-processed exports (3mf/sections/audit/unit_scale need OBJ)
        bob_outs: list[Path] = []
        render_out: Path | None = None
        need_obj_temp = bool(not variants and (audit or repair or sections or unit_scale is not None or "3mf" in want_exports))
        obj_path = target_dir / f"{name}.obj"

        for ext in want_exports:
            if ext in ("glb", "obj", "stl"):
                bob_outs.append(target_dir / f"{name}.{ext}")
            elif ext in ("png", "gif") and render_out is None:
                render_out = target_dir / f"{name}.{ext}"

        if need_obj_temp and obj_path not in bob_outs:
            bob_outs.append(obj_path)

        batch_exts: list[str] | None = None
        temp_variant_obj = False
        if variants:
            batch_exts = [e for e in want_exports if e in ("glb", "obj", "stl", "3mf", "png")]
            if (audit or repair or sections or unit_scale is not None or "3mf" in want_exports) and "obj" not in batch_exts:
                batch_exts.append("obj")
                temp_variant_obj = True
            if not batch_exts:
                batch_exts = ["glb"]

        records, rc, stderr = _run_bob_eval(
            pipe_file,
            cwd=target_dir,
            outs=None if variants else (bob_outs or None),
            render_out=(None if variants else render_out),
            scene=scene,
            visibility=visibility,
            preview=preview,
            render_size=render_size,
            spp=spp,
            frames=frames,
            fps=fps,
            variants=variants,
            out_dir=(target_dir if variants else None),
            batch_exts=batch_exts,
        )
        if not records or not all(r.get("ok") for r in records):
            result["ok"] = False
            result["bob_rc"] = rc
            result["bob_error"] = (records[-1].get("error") if records else stderr) or stderr
            result["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
            return result

        last_rec = records[-1]
        result["bob_ms"] = sum(float(r.get("elapsed_ms", 0)) for r in records)
        result["parts_count"] = len(last_rec.get("parts", {}))
        result["visibility"] = last_rec.get("visibility")
        warnings.extend(last_rec.get("warnings", []))

        variant_written_objs: list[Path] = []
        for r in records:
            for w in r.get("written", []):
                wp = Path(w)
                cand = target_dir / wp.name
                fpath = str(cand.resolve()) if cand.exists() else w
                if variants and wp.suffix.lower() == ".obj":
                    variant_written_objs.append(Path(fpath))
                    if temp_variant_obj:
                        continue
                if fpath not in files_written and not (need_obj_temp and "obj" not in want_exports and fpath == str(obj_path.resolve())):
                    files_written.append(fpath)

        # In-process pure-Python weld + manifold3d audit + sections + millimeter 3MF (NO Blender launch!)
        if need_obj_temp and obj_path.exists():
            pts, faces, welded = _load_any_mesh(obj_path, weld=True)
            dims_raw = pts.max(axis=0) - pts.min(axis=0)
            if unit_scale is not None:
                eff_scale = float(unit_scale)
            elif "3mf" in want_exports and not declares_mm and float(dims_raw.max()) < 5.0:
                eff_scale = 1000.0
            else:
                eff_scale = 1.0
            if abs(eff_scale - 1.0) > 1e-9:
                pts = pts * eff_scale
                result["applied_unit_scale"] = eff_scale
                # Keep requested STL/OBJ exports consistent with effective unit_scale
                if "stl" in want_exports:
                    ps = target_dir / f"{name}.stl"
                    ps.write_bytes(_binary_stl(pts, faces))
                    if str(ps.resolve()) not in files_written:
                        files_written.append(str(ps.resolve()))
                if "obj" in want_exports:
                    obj_path.write_bytes(_obj_bytes(pts, faces, name))
                    if str(obj_path.resolve()) not in files_written:
                        files_written.append(str(obj_path.resolve()))

            if audit or repair:
                aud = _audit_arrays(pts, faces, welded)
                if repair and not aud["solid_check_passed"]:
                    v_rep, f_rep, patched = mesh_ops.repair_mesh(pts, faces, fill=True)
                    pts, faces = v_rep, f_rep
                    aud = _audit_arrays(pts, faces, welded)
                    aud["patched_triangles"] = int(patched)
                result["audit"] = aud
                if not aud["solid_check_passed"]:
                    result["ok"] = False

            if "3mf" in want_exports:
                p3 = target_dir / f"{name}.3mf"
                p3.write_bytes(three_mf.package(pts.astype(np.float32), faces))
                if str(p3.resolve()) not in files_written:
                    files_written.append(str(p3.resolve()))

            if sections:
                sec_list = []
                for idx, sc in enumerate(sections):
                    ax = str(sc.get("axis", "z")).lower()
                    off = float(sc.get("offset", 0.0))
                    sfmt = str(sc.get("format", "svg")).lower()
                    sname = sc.get("name", f"{name}_sec_{ax}{idx}")
                    meta, raw = _slice_section(pts, faces, ax, off, sfmt)
                    sp = _write_named_file(target_dir, f"{sname}.{sfmt}", raw)
                    meta["path"] = sp
                    sec_list.append(meta)
                    files_written.append(sp)
                result["sections"] = sec_list

            if "obj" not in want_exports:
                obj_path.unlink(missing_ok=True)
        elif variants and variant_written_objs and (audit or repair or sections or unit_scale is not None or "3mf" in want_exports):
            v_audits = []
            for v_idx, v_obj in enumerate(variant_written_objs):
                if not v_obj.exists():
                    continue
                pts, faces, welded = _load_any_mesh(v_obj, weld=True)
                dims_raw = pts.max(axis=0) - pts.min(axis=0)
                if unit_scale is not None:
                    eff_scale = float(unit_scale)
                elif "3mf" in want_exports and not declares_mm and float(dims_raw.max()) < 5.0:
                    eff_scale = 1000.0
                else:
                    eff_scale = 1.0
                if abs(eff_scale - 1.0) > 1e-9:
                    pts = pts * eff_scale
                    result["applied_unit_scale"] = eff_scale
                    if "stl" in want_exports:
                        v_stl = v_obj.with_suffix(".stl")
                        v_stl.write_bytes(_binary_stl(pts, faces))
                    if "obj" in want_exports:
                        v_obj.write_bytes(_obj_bytes(pts, faces, v_obj.stem))
                if "3mf" in want_exports:
                    v_3mf = v_obj.with_suffix(".3mf")
                    v_3mf.write_bytes(three_mf.package(pts.astype(np.float32), faces))
                    if str(v_3mf.resolve()) not in files_written:
                        files_written.append(str(v_3mf.resolve()))
                if audit or repair:
                    aud = _audit_arrays(pts, faces, welded)
                    if repair and not aud["solid_check_passed"]:
                        v_rep, f_rep, patched = mesh_ops.repair_mesh(pts, faces, fill=True)
                        pts, faces = v_rep, f_rep
                        aud = _audit_arrays(pts, faces, welded)
                        aud["patched_triangles"] = int(patched)
                    aud["file"] = str(v_obj.resolve())
                    v_audits.append(aud)
                    if not aud["solid_check_passed"]:
                        result["ok"] = False
                if sections and v_idx == len(variant_written_objs) - 1:
                    sec_list = []
                    for idx, sc in enumerate(sections):
                        ax = str(sc.get("axis", "z")).lower()
                        off = float(sc.get("offset", 0.0))
                        sfmt = str(sc.get("format", "svg")).lower()
                        sname = sc.get("name", f"{name}_sec_{ax}{idx}")
                        meta, raw = _slice_section(pts, faces, ax, off, sfmt)
                        sp = _write_named_file(target_dir, f"{sname}.{sfmt}", raw)
                        meta["path"] = sp
                        sec_list.append(meta)
                        files_written.append(sp)
                    result["sections"] = sec_list
                if temp_variant_obj:
                    v_obj.unlink(missing_ok=True)
            if v_audits:
                result["variant_audits"] = v_audits
                result["audit"] = v_audits[-1]

        # Extra bob render if BOTH png and gif were requested
        if not variants and "png" in want_exports and "gif" in want_exports:
            second_fmt = "gif" if (render_out and render_out.suffix.lower() == ".png") else "png"
            second_out = target_dir / f"{name}.{second_fmt}"
            r2, _, _ = _run_bob_eval(pipe_file, cwd=target_dir, render_out=second_out, scene=scene, visibility=False, render_size=render_size, spp=spp, frames=(frames if second_fmt == "gif" else 1), fps=fps)
            if r2 and r2[-1].get("ok") and second_out.exists():
                files_written.append(str(second_out.resolve()))

        if qa_check and files_written:
            qa_res = _run_qa_check(files_written)
            result["qa"] = qa_res
            if qa_res.get("overall_passed") is False:
                result["ok"] = False

        result["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
        return result
    finally:
        _ACTIVE_OUT_DIR.reset(out_token)


@server.tool()
def cad_audit(
    paths: list[str] | None = None,
    weld: bool = True,
    scale: float = 1.0,
    repair: bool = False,
    fill_small_holes: bool = False,
    simplify_target: int | None = None,
    check_pairs: bool = False,
    tolerance: float = 1e-6,
    export_format: Literal["obj", "stl", "3mf"] | None = None,
    out_dir: str | None = None,
    instances: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Audit (and optionally weld, repair, simplify, pair-check, export) ANY mesh path(s) or positioned instances."""
    t0 = time.perf_counter()
    items = []
    solids_for_pairs = {}
    all_ok = True
    save_dir = Path(out_dir).resolve() if out_dir else None
    if save_dir:
        save_dir.mkdir(parents=True, exist_ok=True)

    entries: list[dict[str, Any]] = [{"path": p} for p in (paths or [])]
    if instances:
        entries.extend(instances)

    for idx, entry in enumerate(entries):
        fp = Path(entry["path"]).resolve()
        inst_name = str(entry.get("name") or fp.stem)
        if inst_name in solids_for_pairs:
            inst_name = f"{inst_name}_{idx}"
        rot = tuple(float(x) for x in entry.get("rotate_deg", (0, 0, 0)))
        off = tuple(float(x) for x in entry.get("offset", (0, 0, 0)))
        has_xform = any(abs(a) > 1e-9 for a in rot) or any(abs(a) > 1e-9 for a in off)

        if not fp.exists():
            all_ok = False
            items.append({"name": inst_name, "file": str(fp), "solid_check_passed": False, "error": "file_not_found"})
            continue
        try:
            pts, faces, welded = _load_any_mesh(fp, weld=weld, scale=scale)
            patched = 0
            if repair:
                pts, faces, patched = mesh_ops.repair_mesh(pts, faces, fill=fill_small_holes)
            if simplify_target is not None:
                pts, faces = mesh_ops.simplify_mesh(pts, faces, int(simplify_target))
            if has_xform:
                xsolid = md.Manifold(md.Mesh64(pts, np.asarray(faces, dtype=np.uint64)))
                if xsolid.status() != md.Error.NoError or xsolid.is_empty():
                    raise ValueError(f"Cannot transform non-manifold mesh: {xsolid.status()}")
                if any(abs(a) > 1e-9 for a in rot):
                    xsolid = xsolid.rotate(rot)
                if any(abs(a) > 1e-9 for a in off):
                    xsolid = xsolid.translate(off)
                xm = xsolid.to_mesh64()
                pts = np.asarray(xm.vert_properties[:, :3], dtype=np.float64)
                faces = np.asarray(xm.tri_verts, dtype=np.int64)
            aud = _audit_arrays(pts, faces, welded)
            aud["file"] = str(fp)
            if entry.get("name") is not None or has_xform:
                aud["name"] = inst_name
            if repair:
                aud["patched_triangles"] = int(patched)
            if not aud["solid_check_passed"]:
                all_ok = False

            if check_pairs and aud["solid_check_passed"]:
                solid = md.Manifold(md.Mesh64(pts, np.asarray(faces, dtype=np.uint64)))
                solids_for_pairs[inst_name] = {
                    "solid": solid,
                    "bounds": np.asarray(solid.bounding_box()).reshape(2, 3),
                }

            if export_format:
                dest_dir = save_dir or fp.parent
                stem = inst_name if (entry.get("name") or has_xform) else fp.stem
                out_name = f"{stem}_audited.{export_format}"
                if export_format == "3mf":
                    raw = three_mf.package(pts.astype(np.float32), faces)
                elif export_format == "stl":
                    raw = _binary_stl(pts, faces)
                else:
                    raw = _obj_bytes(pts, faces, stem)
                aud["exported_path"] = _write_named_file(dest_dir, out_name, raw)

            items.append(aud)
        except Exception as exc:
            all_ok = False
            items.append({"name": inst_name, "file": str(fp), "solid_check_passed": False, "error": str(exc)})

    pair_results = []
    if check_pairs and len(solids_for_pairs) >= 2:
        pair_results = assembly.check_pairs(solids_for_pairs, float(tolerance))
        if any(r["status"] == "interference" for r in pair_results):
            all_ok = False

    return {
        "overall_passed": all_ok,
        "count": len(items),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "results": items,
        "pair_checks": pair_results,
    }


@server.tool()
def cad_drawing(
    mode: Literal["section", "plate"],
    out_dir: str,
    mesh_path: str | None = None,
    planes: list[dict[str, Any]] | None = None,
    plate_params: dict[str, Any] | None = None,
    weld: bool = True,
    scale: float = 1.0,
) -> dict[str, Any]:
    """Generate SVG/DXF cross-sections from any mesh path OR CNC/laser A3 plate drawings (PDF/DXF/CSV/STL/3MF)."""
    t0 = time.perf_counter()
    target_dir = Path(out_dir).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    if mode == "section":
        if not mesh_path or not planes:
            raise ValueError("mode='section' requires mesh_path and planes=[{axis, offset, format, name?}]")
        fp = Path(mesh_path).resolve()
        pts, faces, welded = _load_any_mesh(fp, weld=weld, scale=scale)
        outputs = []
        for idx, pl in enumerate(planes):
            ax = str(pl.get("axis", "z")).lower()
            off = float(pl["offset"])
            fmt = str(pl.get("format", "svg")).lower()
            sname = pl.get("name", f"{fp.stem}_{ax}_{idx}")
            meta, raw = _slice_section(pts, faces, ax, off, fmt)
            out_fp = _write_named_file(target_dir, f"{sname}.{fmt}", raw)
            meta["path"] = out_fp
            outputs.append(meta)
        return {"ok": True, "mode": "section", "welded_verts": welded, "sections": outputs, "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1)}

    if not plate_params:
        raise ValueError("mode='plate' requires plate_params dict matching sculta_plate_drawing")
    pp = dict(plate_params)
    if "holes" in pp and pp["holes"] is not None:
        pp["holes"] = [plate_drawing.Hole(**h) if isinstance(h, dict) else h for h in pp["holes"]]
    if "pockets" in pp and pp["pockets"] is not None:
        pp["pockets"] = [plate_drawing.Pocket(**pk) if isinstance(pk, dict) else pk for pk in pp["pockets"]]
    with _OUT_LOCK:
        _, tok = _set_out_dir(target_dir)
        try:
            res = _REG.tools["sculta_plate_drawing"](**pp)
        finally:
            _ACTIVE_OUT_DIR.reset(tok)
    return {"ok": True, "mode": "plate", "result": res, "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1)}


@server.tool()
def cad_motion(
    kind: Literal["slider_crank", "four_bar", "cam", "planetary_motion", "assembly_motion"],
    params: dict[str, Any],
    out_dir: str,
) -> dict[str, Any]:
    """Unified kinematics engine wrapping sculta's exact solvers & CSV/video exporters."""
    t0 = time.perf_counter()
    target_dir = Path(out_dir).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    tool_map = {
        "slider_crank": "sculta_slider_crank",
        "four_bar": "sculta_four_bar",
        "cam": "sculta_cam",
        "planetary_motion": "sculta_planetary_motion",
    }
    if kind in tool_map:
        mp = dict(params)
        if kind == "slider_crank" and mp.get("gear_stages"):
            mp["gear_stages"] = [slider_crank.GearStage(**g) if isinstance(g, dict) else g for g in mp["gear_stages"]]
        with _OUT_LOCK:
            _, tok = _set_out_dir(target_dir)
            try:
                res = _REG.tools[tool_map[kind]](**mp)
            finally:
                _ACTIVE_OUT_DIR.reset(tok)
        return {"ok": True, "kind": kind, "result": res, "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1)}

    # assembly_motion sweep directly on arbitrary paths
    samples = int(params.get("samples", 12))
    if samples < 2:
        raise ValueError(f"assembly_motion requires samples >= 2, got {samples}")
    parts_cfg = params["parts"]
    loaded: dict[str, Any] = {}
    for p in parts_cfg:
        fp = Path(p["path"]).resolve()
        pts, faces, _ = _load_any_mesh(fp, weld=True)
        solid = md.Manifold(md.Mesh64(pts, np.asarray(faces, dtype=np.uint64)))
        loaded[p["name"]] = {
            "solid": solid,
            "bounds": np.asarray(solid.bounding_box()).reshape(2, 3),
        }
    report, csv_bytes, png_bytes = assembly_motion.sweep(
        loaded,
        params["moving"],
        tuple(params.get("travel", (0, 0, 0))),
        tuple(params.get("rotation_deg", (0, 0, 0))),
        tuple(params.get("pivot", (0, 0, 0))),
        samples,
        float(params.get("tolerance", 1e-6)),
    )
    csv_path = _write_named_file(target_dir, "assembly_motion.csv", csv_bytes)
    diagnostic_png = _write_named_file(target_dir, "assembly_motion_peak.png", png_bytes) if png_bytes else None
    return {
        "ok": True,
        "kind": "assembly_motion",
        "report": report,
        "csv_path": csv_path,
        "diagnostic_png": diagnostic_png,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }


@server.tool()
def cad_preview(
    path: str,
    script: str | None = None,
    lan: bool = True,
    stop: bool = False,
    open_browser: bool = True,
    title: str | None = None,
    preset: str | None = None,
    refs: list[str] | None = None,
) -> dict[str, Any]:
    """One-call live interactive 3D preview (.glb/.gltf -> WebGL2 PBR viewer; .pipe -> bob-live)."""
    full = str(Path(path).resolve())
    low = full.lower()
    if stop:
        with _PREVIEWS_LOCK:
            closed = _close_preview(full)
        return {"ok": True, "status": "closed" if closed else "not_open"}

    is_glb = low.endswith((".glb", ".gltf"))
    if not is_glb and not low.endswith(".pipe"):
        raise ValueError("path must be a .glb/.gltf (PBR photoreal) or .pipe (CAD concept) file")

    def _fix_lan_url(raw_lan: str | None) -> str | None:
        if not raw_lan or not lan:
            return raw_lan
        u = urlsplit(raw_lan)
        host = u.hostname or ""
        if host.startswith(("198.18.", "198.19.", "100.", "169.254.", "127.")):
            try:
                if str(SKILL_SCRIPTS_DIR) not in sys.path:
                    sys.path.insert(0, str(SKILL_SCRIPTS_DIR))
                glp = importlib.import_module("glb_live_preview")
                real_ip = glp.detect_lan_ip()
                if real_ip:
                    port_s = f":{u.port}" if u.port else ""
                    q_s = f"?{u.query}" if u.query else ""
                    return f"{u.scheme}://{real_ip}{port_s}{u.path}{q_s}"
            except Exception:
                pass
        return raw_lan

    if is_glb:
        glb_srv = SKILL_SCRIPTS_DIR / "glb_live_preview.py"
        if not glb_srv.is_file():
            return {"ok": False, "error": f"glb_live_preview.py not found: {glb_srv}", "path": full}
        if not Path(full).is_file():
            raise FileNotFoundError(f"GLB file not found: {full}")
        cwd = str(Path(full).parent)
        with _PREVIEWS_LOCK:
            item = _PREVIEWS.get(full)
            if item and item[0].poll() is not None:
                _close_preview(full)
                item = None
            if item is None:
                argv = [sys.executable, str(glb_srv), full, "--json"]
                if title:
                    argv += ["--title", str(title)]
                if preset in ("luxury_dark", "museum_gallery", "apple_minimal"):
                    argv += ["--preset", preset]
                for rp in (refs or []):
                    argv += ["--ref", str(rp)]
                if lan:
                    argv.append("--lan")
                if not open_browser:
                    argv.append("--no-open")
                proc = subprocess.Popen(
                    argv,
                    cwd=cwd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    creationflags=_NO_WINDOW,
                )
                line = proc.stdout.readline().decode("utf-8", "replace").strip() if proc.stdout else ""
                try:
                    info = json.loads(line) if line else None
                except Exception:
                    info = None
                if not isinstance(info, dict) or not info.get("url"):
                    _terminate_proc(proc)
                    err_txt = ""
                    if proc.stderr:
                        try:
                            err_txt = proc.stderr.read().decode("utf-8", "replace").strip()
                        except Exception:
                            pass
                    return {"ok": False, "error": err_txt or line or "glb_live_preview failed", "path": full}
                _PREVIEWS[full] = (proc, info)
            else:
                info = item[1]
        return {
            "ok": True,
            "engine": "glb_webgl2_pbr",
            "url": info.get("url"),
            "lan_url": _fix_lan_url(info.get("lan")),
            "path": full,
            "refs": info.get("refs", 0),
        }

    if not BOB_LIVE_PY.is_file():
        return {"ok": False, "error": f"bob-live.py not found ({BOB_LIVE_PY}); set BOB_LIVE_PY or install bob for live browser preview", "path": full}

    if script is not None:
        fp = Path(full)
        fp.parent.mkdir(parents=True, exist_ok=True)
        clean_src = script.lstrip("\ufeff")
        if not fp.exists() or fp.read_text(encoding="utf-8") != clean_src:
            fp.write_text(clean_src, encoding="utf-8", newline="\n")

    if not Path(full).is_file():
        raise FileNotFoundError(f".pipe file not found: {full}")

    cwd = str(Path(full).parent)
    py_exe = str(BOB_LIVE_PY_EXE) if BOB_LIVE_PY_EXE.exists() else sys.executable
    with _PREVIEWS_LOCK:
        item = _PREVIEWS.get(full)
        if item and (item[0].poll() is not None or (lan and "lan" not in item[1])):
            _close_preview(full)
            item = None
        if item is None:
            argv = [py_exe, str(BOB_LIVE_PY), full, "--json", "--stdin", "--cwd", cwd]
            if lan:
                argv.append("--lan")
            if not open_browser:
                argv.append("--no-open")
            proc = subprocess.Popen(
                argv,
                cwd=cwd,
                env=_bob_env(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=_NO_WINDOW,
            )
            line = proc.stdout.readline().decode("utf-8", "replace").strip() if proc.stdout else ""
            try:
                info = json.loads(line) if line else None
            except Exception:
                info = None
            if not isinstance(info, dict) or "url" not in info:
                _terminate_proc(proc)
                err_txt = ""
                if proc.stderr:
                    try:
                        err_txt = proc.stderr.read().decode("utf-8", "replace").strip()
                    except Exception:
                        pass
                msg = err_txt or line or f"bob-live exited with code {proc.returncode}"
                return {"ok": False, "error": msg, "path": full}
            if info.get("already_open"):
                try:
                    proc.wait(timeout=2)
                except Exception:
                    _terminate_proc(proc)
            else:
                _PREVIEWS[full] = (proc, info)
        else:
            info = item[1]

    # Wait briefly for bob-live to reflect current script text
    deadline = time.monotonic() + 20.0
    state = {}
    while time.monotonic() < deadline:
        try:
            state = _preview_state(info["url"])
            if state.get("status") in ("ok", "error") or state.get("parts") is not None:
                break
        except Exception:
            pass
        time.sleep(0.2)

    fixed_lan = _fix_lan_url(info.get("lan"))
    if state.get("status") == "error":
        return {
            "ok": False,
            "error": state.get("error"),
            "url": info.get("url"),
            "lan_url": fixed_lan,
            "path": full,
            "state": state,
        }

    return {
        "ok": True,
        "engine": "bob_live_cad",
        "already_open": bool(info.get("already_open", False)),
        "url": info.get("url"),
        "lan_url": fixed_lan,
        "path": full,
        "state": state,
    }


if __name__ == "__main__":
    # Pre-warm scipy.linalg.blas on the main thread before FastMCP/anyio spawns worker threads
    # (prevents Windows _fblas lazy-import deadlock inside anyio worker threads).
    try:
        import scipy.linalg.blas  # noqa: F401
    except Exception:
        pass
    server.run()
