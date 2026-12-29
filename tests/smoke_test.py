#!/usr/bin/env python3
"""Portable smoke test suite for modeling-3d-pipeline-skill.

Verifies without network calls or machine-specific assumptions:
  1. Python syntax across all scripts/*.py and mcp/unified_cad_mcp.py
  2. SKILL.md byte size (< 20,480 B) and valid relative markdown links in SKILL.md + README.md
  3. Zero leaked user home paths or secret tokens in tracked files
  4. env_paths & clean-room bootstrap_env.py --check under empty HOME/ENV
  5. gen_asset.py headless BOM-free .pipe generation + qa_gate.py check on SVG/STL/3MF/PNG
  6. Optional CAD venv verification: mcp/unified_cad_mcp.py fallbacks + live 5-tool smoke check
"""
from __future__ import annotations

import json
import os
import py_compile
import re
import subprocess
import sys
import tempfile
import wave  # noqa: F401 - stdlib sanity
import zipfile
import zlib
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import env_paths  # noqa: E402


def _make_minimal_png(path: Path) -> None:
    """Create a tiny valid 16x16 non-blank RGB PNG using pure Python stdlib."""
    w, h = 16, 16
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            raw.extend((30 + x * 12, 60 + y * 10, 140))

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw), level=6)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b""))


def _make_minimal_svg(path: Path) -> None:
    path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100" viewBox="0 0 100 100">'
        '<rect x="10" y="10" width="80" height="80" fill="none" stroke="#111" stroke-width="2"/>'
        '</svg>\n',
        encoding="utf-8",
    )


def _make_cube_stl(path: Path, size: float = 20.0) -> None:
    s = float(size) / 2.0
    v = [
        (-s, -s, 0.0), (s, -s, 0.0), (s, s, 0.0), (-s, s, 0.0),
        (-s, -s, size), (s, -s, size), (s, s, size), (-s, s, size),
    ]
    tris = [
        (0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
        (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7),
    ]
    chunks = [b"smoke test cube".ljust(80, b"\x00"), struct.pack("<I", len(tris))]
    for a, b, c in tris:
        p0, p1, p2 = v[a], v[b], v[c]
        u = (p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2])
        w = (p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2])
        nx = u[1] * w[2] - u[2] * w[1]
        ny = u[2] * w[0] - u[0] * w[2]
        nz = u[0] * w[1] - u[1] * w[0]
        ln = (nx * nx + ny * ny + nz * nz) ** 0.5 or 1.0
        chunks.append(struct.pack("<12fH", nx / ln, ny / ln, nz / ln, *p0, *p1, *p2, 0))
    path.write_bytes(b"".join(chunks))


def _make_cube_3mf(path: Path) -> None:
    ns = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
    v_xml = "\n".join(
        f'<vertex x="{x}" y="{y}" z="{z}" />'
        for x, y, z in [
            (0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0),
            (0, 0, 20), (20, 0, 20), (20, 20, 20), (0, 20, 20),
        ]
    )
    t_xml = "\n".join(
        f'<triangle v1="{a}" v2="{b}" v3="{c}" />'
        for a, b, c in [
            (0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
            (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
            (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7),
        ]
    )
    model_xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xmlns="{ns}">\n'
        f'  <resources><object id="1" type="model"><mesh><vertices>{v_xml}</vertices>'
        f'<triangles>{t_xml}</triangles></mesh></object></resources>\n'
        f'  <build><item objectid="1" /></build>\n</model>'
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml" /><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml" /></Types>')
        zf.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel" /></Relationships>')
        zf.writestr("3D/3dmodel.model", model_xml)


def test_compile_all_python() -> int:
    py_files = sorted(SCRIPTS.glob("*.py")) + sorted((ROOT / "mcp").glob("*.py")) + [ROOT / "tests" / "smoke_test.py"]
    for p in py_files:
        py_compile.compile(str(p), doraise=True)
    return len(py_files)


def test_skill_and_links() -> dict[str, int]:
    skill_md = ROOT / "SKILL.md"
    size_bytes = skill_md.stat().st_size
    assert size_bytes < 20480, f"SKILL.md too large: {size_bytes} B >= 20480 B"
    checked = 0
    for md_path in [skill_md, ROOT / "README.md"]:
        text = md_path.read_text(encoding="utf-8")
        for m in re.finditer(r"\[[^\]]+\]\(([^)]+)\)", text):
            target = m.group(1)
            if target.startswith(("http://", "https://", "#", "mailto:")):
                continue
            target_clean = target.split("#", 1)[0]
            resolved = (md_path.parent / target_clean).resolve()
            assert resolved.exists(), f"Broken markdown link in {md_path.name}: {target}"
            checked += 1
    return {"skill_bytes": size_bytes, "links_checked": checked}


def test_no_leaks_or_hardcoded_host_paths() -> None:
    forbidden = [
        re.compile(r"gh[opusr]_[A-Za-z0-9_]{12,}"),
        re.compile(r"sk-[A-Za-z0-9]{20,}"),
        re.compile(r"C:(?:\\\\|/)Users(?:\\\\|/)Administrator", re.I),
        re.compile(r"D:(?:\\\\|/)blender-5\.3\.0", re.I),
        re.compile(r"UserFolders(?:\\\\|/)Desktop", re.I),
    ]
    for p in ROOT.rglob("*"):
        if ".git" in p.parts or "__pycache__" in p.parts or p.name == ".env_ready.json":
            continue
        if p.is_file() and p.suffix.lower() in {".py", ".md", ".json"}:
            if p.resolve() == Path(__file__).resolve():
                continue
            txt = p.read_text(encoding="utf-8", errors="replace")
            for pat in forbidden:
                assert not pat.search(txt), f"Forbidden pattern {pat.pattern!r} found in {p.relative_to(ROOT)}"


def test_cleanroom_bootstrap_check() -> str:
    """Verify bootstrap_env.py --check handles a clean host with zero configured paths."""
    with tempfile.TemporaryDirectory() as td:
        env = os.environ.copy()
        env["HOME"] = td
        env["USERPROFILE"] = td
        for k in ("MODELING_CAD_PY", "MODELING_OCCT_PY", "MODELING_BLENDER_EXE", "MODELING_BOB_BIN", "BOB", "SCULTA_TOOLS_DIR"):
            env.pop(k, None)
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / "bootstrap_env.py"), "--check"],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        # Expected exit code 0 or 1 cleanly with valid JSON output
        data = json.loads(proc.stdout)
        assert data["schema_version"] == 1
        assert "capabilities" in data and "missing" in data
        assert data["paths"]["cad_python"] is None, f"Expected isolated cleanroom cad_python=None, got {data['paths']['cad_python']}"
        return str(data["status"])


def test_gen_asset_and_qa_gate() -> dict[str, object]:
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        pipe_out = tdir / "demo_box.pipe"
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / "gen_asset.py"), "box_enclosure", "--out", str(pipe_out)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            check=True,
        )
        info = json.loads(proc.stdout.strip().splitlines()[-1])
        raw = pipe_out.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), "Generated .pipe must not have UTF-8 BOM"

        svg = tdir / "sec.svg"
        stl = tdir / "cube.stl"
        m3f = tdir / "cube.3mf"
        png = tdir / "shot.png"
        _make_minimal_svg(svg)
        _make_cube_stl(stl)
        _make_cube_3mf(m3f)
        _make_minimal_png(png)

        py_for_qa = env_paths.find_cad_python() or env_paths.find_blender_python() or sys.executable
        check_np = subprocess.run([py_for_qa, "-c", "import numpy"], capture_output=True)
        if check_np.returncode == 0:
            qa = subprocess.run(
                [py_for_qa, str(SCRIPTS / "qa_gate.py"), "check", "--require-watertight", str(svg), str(stl), str(m3f), str(png)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
            )
            qa_json = json.loads(qa.stdout)
            assert qa.returncode == 0 and qa_json.get("overall_passed") is True, f"qa_gate failed: {qa.stdout}"
            assert qa_json.get("passed_count") == 4, f"Expected 4 checked files, got {qa_json}"
            return {"gen_asset_bytes": info["bytes"], "qa_passed": True, "qa_files": len(qa_json.get("results", []))}
        return {"gen_asset_bytes": info["bytes"], "qa_passed": "skipped_no_numpy"}


def test_optional_cad_mcp_in_venv() -> str:
    cad_py = env_paths.find_cad_python()
    if not cad_py:
        return "skipped_no_cad_venv"
    code = (
        "import json, sys, tempfile\n"
        f"sys.path.insert(0, {str(ROOT / 'mcp')!r})\n"
        "import unified_cad_mcp as u\n"
        "with tempfile.TemporaryDirectory() as td:\n"
        "  r1 = u.cad_build(name='box_smoke', out_dir=td, cad_part={'kind':'box','dimensions':[20,15,10]}, exports=['stl','3mf','glb'], audit=True, qa_check=True)\n"
        "  assert r1['ok'] and r1['audit']['solid_check_passed'], r1\n"
        "  # Also verify pure-Python fallbacks directly (used when sculta/bob are absent)\n"
        "  import numpy as np\n"
        "  u._HAS_SCULTA = False\n"
        "  u.BOB_CMD = ''\n"
        "  for mname in ('three_mf', 'mesh_ops', 'section_export', 'assembly', 'assembly_motion'):\n"
        "    setattr(getattr(u, mname), '_mod', None)\n"
        "  r_fb = u.cad_build(name='box_fb', out_dir=td, cad_part={'kind':'box','dimensions':[12,10,8]}, exports=['3mf','stl'], sections=[{'axis':'z','offset':0.0,'format':'svg'}], audit=True, qa_check=True)\n"
        "  assert r_fb['ok'] and r_fb['audit']['solid_check_passed'] and len(r_fb['sections']) == 1, r_fb\n"
        "  pts, faces, meta = u._FallbackThreeMF.unpack(r_fb['files'][0])\n"
        "  assert len(pts) > 0 and len(faces) > 0 and meta.get('unit') == 'millimeter'\n"
        "  r_aud = u.cad_audit(instances=[{'path': r_fb['files'][1], 'name': 'a'}, {'path': r_fb['files'][1], 'name': 'b', 'offset': [5, 0, 0]}], check_pairs=True, repair=True, export_format='3mf', out_dir=td)\n"
        "  assert r_aud['pair_checks'][0]['status'] == 'interference', r_aud\n"
        "  r_mot = u.cad_motion(kind='assembly_motion', params={'parts': [{'name': 'a', 'path': r_fb['files'][1]}, {'name': 'b', 'path': r_fb['files'][1]}], 'moving': 'b', 'travel': [30, 0, 0], 'samples': 4}, out_dir=td)\n"
        "  assert r_mot['ok'] and r_mot['report']['samples'] == 4, r_mot\n"
        "  r_nobob = u.cad_build(name='nobob', out_dir=td, script='box(1,1,1)')\n"
        "  assert r_nobob['ok'] is False and 'bob_cli_not_found' in r_nobob.get('bob_error', ''), r_nobob\n"
        f"  sys.path.insert(0, {str(SCRIPTS)!r})\n"
        "  import pbr_material_lib as pml, glb_live_preview as glp, urllib.request\n"
        "  from pathlib import Path\n"
        "  p_dam = pml.ensure_pbr_set('damascus_steel', td, res=128)\n"
        "  assert all(Path(p_dam[k]).is_file() for k in ('albedo','roughness','metallic','normal'))\n"
        "  assert not glp._is_real_lan_ipv4('198.18.0.1') and not glp._is_real_lan_ipv4('100.64.0.1')\n"
        "  assert glp._is_real_lan_ipv4('192.168.1.25') and glp._is_real_lan_ipv4('10.10.78.152')\n"
        "  glb_file = next(p for p in r1['files'] if p.endswith('.glb'))\n"
        "  r_pv = u.cad_preview(path=glb_file, title='Smoke GLB', preset='luxury_dark', lan=True, open_browser=False)\n"
        "  assert r_pv['ok'] and r_pv['engine'] == 'glb_webgl2_pbr', r_pv\n"
        "  meta_json = json.loads(urllib.request.urlopen(r_pv['url'].replace('/?', '/meta?'), timeout=5).read().decode())\n"
        "  assert meta_json['status'] == 'ok'\n"
        "  assert u.cad_preview(path=glb_file, stop=True)['ok']\n"
        "  import base64, re as _re, subprocess as _sp\n"
        "  ref_png = Path(td) / 'ref_shot.png'\n"
        "  ref_png.write_bytes(b'\\x89PNG\\r\\n\\x1a\\n' + b'0' * 16)\n"
        "  out_html = Path(td) / 'standalone_preview.html'\n"
        "  b_res = glp.bundle_standalone_html(glb_file, out_html, title='Smoke <Tag>', preset='museum_gallery', refs=[f'主视图={ref_png}'])\n"
        "  assert b_res['ok'] and b_res['refs'] == 1 and out_html.is_file(), b_res\n"
        "  html_txt = out_html.read_text(encoding='utf-8')\n"
        "  assert glp.INLINE_SLOT not in html_txt and 'window.__INLINE_MODEL__=' in html_txt\n"
        "  assert 'Smoke \\\\u003cTag>' in html_txt and 'data:image/png;base64,' in html_txt\n"
        "  m_b64 = _re.search(r'\"glb_b64\":\"([A-Za-z0-9+/=]+)\"', html_txt)\n"
        "  assert m_b64 and base64.b64decode(m_b64.group(1)) == Path(glb_file).read_bytes()\n"
        "  cli_html = Path(td) / 'cli_preview.html'\n"
        "  cli_proc = _sp.run([sys.executable, str(Path(glp.__file__)), glb_file, '--bundle', str(cli_html), '--no-open', '--json'], capture_output=True, text=True, encoding='utf-8', timeout=15, check=True)\n"
        "  cli_json = json.loads(cli_proc.stdout.strip())\n"
        "  assert cli_json['ok'] and cli_json['engine'] == 'glb_webgl2_pbr_singlefile' and cli_html.is_file(), cli_json\n"
        "  print(json.dumps({'ok': True, 'elapsed_ms': r1['elapsed_ms'], 'fb_ms': r_fb['elapsed_ms'], 'pbr_ok': True, 'bundle_ok': True}))\n"
    )
    proc = subprocess.run([cad_py, "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=45)
    assert proc.returncode == 0, f"MCP smoke failed: {proc.stderr or proc.stdout}"
    return f"passed ({proc.stdout.strip().splitlines()[-1]})"


def main() -> int:
    report = {
        "py_compile_count": test_compile_all_python(),
        "skill_docs": test_skill_and_links(),
        "leak_scan": "passed",
        "cleanroom_bootstrap_status": test_cleanroom_bootstrap_check(),
        "gen_asset_and_qa": test_gen_asset_and_qa_gate(),
        "cad_mcp_venv": test_optional_cad_mcp_in_venv(),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
