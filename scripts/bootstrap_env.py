#!/usr/bin/env python3
"""One-shot prerequisite detector, open-source auto-installer & zero-token readiness cache.

Problem solved:
  1. New GitHub downloaders need missing open-source runtimes installed cleanly.
  2. Returning turns MUST NOT waste thousands of tokens re-probing tools every time.
  -> Run `bootstrap_env.py --auto` ONCE (or check `scripts/.env_ready.json` via 1 fast read_file).
     Subsequent invocations skip probing entirely until `--recheck` is explicitly passed.

Usage:
  python bootstrap_env.py --check          # Read-only environment audit JSON
  python bootstrap_env.py --auto           # Detect & install missing Python/OCCT/Blender extensions + write stamp
  python bootstrap_env.py --auto --with-occt --with-blender-ext
  python bootstrap_env.py --auto --install-blender   # Also tries winget/brew on OS if Blender missing
  python bootstrap_env.py --recheck        # Force refresh scripts/.env_ready.json
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
import env_paths  # noqa: E402

CORE_CAD_PACKAGES = [
    "numpy>=1.26,<3",
    "trimesh>=4.5,<5",
    "manifold3d>=3.0,<5",
    "fast-simplification>=0.1.10,<0.3",
    "ezdxf>=1.4,<2",
    "Pillow>=10.1,<14",
    "pydantic>=2.8,<3",
    "mcp>=1.2,<2",
]
OCCT_PACKAGES = ["build123d>=0.10"]


def _run(cmd: list[str], timeout: int = 300) -> tuple[int, str, str]:
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()


def _probe_python_modules(py_exe: str | None, mods: list[str]) -> dict[str, bool]:
    if not py_exe or not Path(py_exe).exists():
        return {m: False for m in mods}
    code = "import json, importlib.util; mods=%r; print(json.dumps({m: importlib.util.find_spec(m) is not None for m in mods}))" % (mods,)
    rc, out, _ = _run([py_exe, "-c", code], timeout=25)
    if rc == 0 and out:
        try:
            return json.loads(out.splitlines()[-1])
        except Exception:
            pass
    return {m: False for m in mods}


def _probe_blender_info(blender_exe: str | None) -> dict[str, Any]:
    if not blender_exe or not Path(blender_exe).exists():
        return {"installed": False}
    expr = (
        "import bpy, sys, json; "
        "cp=bpy.context.preferences.addons['cycles'].preferences; "
        "gpus=[]; "
        "\nfor b in ('OPTIX','CUDA','HIP','METAL','ONEAPI'):\n"
        "  try:\n"
        "    cp.compute_device_type=b; cp.get_devices()\n"
        "    devs=[d.name for d in cp.devices if d.type==b]\n"
        "    if devs: gpus.append({'backend':b,'devices':devs})\n"
        "  except Exception: pass\n"
        "print('BLENDER_INFO:' + json.dumps({'version':bpy.app.version_string,"
        "'mpfb':any('mpfb' in m for m in sys.modules) or any('mpfb' in a for a in bpy.context.preferences.addons.keys()),"
        "'vrm':any(m.endswith('vrm') or '.vrm.' in m for m in sys.modules) or any(a.endswith('vrm') or '.vrm' in a for a in bpy.context.preferences.addons.keys()),'gpus':gpus}))"
    )
    rc, out, err = _run([blender_exe, "--background", "--python-expr", expr], timeout=45)
    for ln in out.splitlines():
        if ln.startswith("BLENDER_INFO:"):
            try:
                info = json.loads(ln[len("BLENDER_INFO:"):])
                info["installed"] = True
                return info
            except Exception:
                break
    return {"installed": True, "version": "unknown", "probe_err": (err or out)[-200:]}


def detect_all() -> dict[str, Any]:
    prev_ignore = os.environ.get("MODELING_IGNORE_ENV_STAMP")
    os.environ["MODELING_IGNORE_ENV_STAMP"] = "1"
    try:
        return _detect_all_live()
    finally:
        if prev_ignore is None:
            os.environ.pop("MODELING_IGNORE_ENV_STAMP", None)
        else:
            os.environ["MODELING_IGNORE_ENV_STAMP"] = prev_ignore


def _detect_all_live() -> dict[str, Any]:
    uv = env_paths.find_uv()
    cad_py = env_paths.find_cad_python()
    occt_py = env_paths.find_occt_python()
    blender = env_paths.find_blender()
    blender_py = env_paths.find_blender_python(blender)
    bob = env_paths.find_bob()
    sculta_tools = env_paths.find_sculta_tools_dir()
    cjk_font = env_paths.find_cjk_font()

    cad_mods = _probe_python_modules(cad_py, ["numpy", "manifold3d", "trimesh", "fast_simplification", "ezdxf", "PIL", "mcp"])
    occt_mods = _probe_python_modules(occt_py, ["build123d"])
    bl_info = _probe_blender_info(blender)

    cad_ready = bool(cad_py and all(cad_mods.get(k) for k in ("numpy", "manifold3d", "trimesh", "PIL")))
    occt_ready = bool(occt_py and occt_mods.get("build123d"))
    blender_ready = bool(bl_info.get("installed"))

    caps = {
        "unified_cad_mcp": bool(cad_ready and cad_mods.get("mcp")),
        "mesh_qa_dfm_ingest": cad_ready,
        "occt_step_cad": occt_ready,
        "blender_render_bake": blender_ready,
        "mpfb2_human": bool(bl_info.get("mpfb")),
        "vrm_import": bool(bl_info.get("vrm")),
        "bob_dsl": bool(bob),
        "sculta_engineering": bool(sculta_tools and cad_ready),
        "cjk_text3d": bool(blender_ready and cjk_font),
    }
    missing = []
    if not cad_ready:
        missing.append("cad_python_venv (numpy, manifold3d, trimesh, fast-simplification, ezdxf, Pillow, mcp)")
    if not occt_ready:
        missing.append("build123d_occt (optional for native .STEP solids)")
    if not blender_ready:
        missing.append("Blender 4.2+/5.x (required for realistic renders, MP4, FBX, MPFB2)")
    elif not bl_info.get("mpfb") or not bl_info.get("vrm"):
        missing.append("Blender extensions mpfb/vrm (optional for rigged characters)")

    status = "ready" if (cad_ready and blender_ready) else ("partial" if (cad_ready or blender_ready) else "missing_prereqs")
    return {
        "schema_version": 1,
        "status": status,
        "checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "os": f"{platform.system()} {platform.release()}",
        "host_python": sys.executable,
        "paths": {
            "uv": uv,
            "cad_python": cad_py,
            "occt_python": occt_py,
            "blender": blender,
            "blender_python": blender_py,
            "bob": bob,
            "sculta_tools_dir": str(sculta_tools) if sculta_tools else None,
            "cjk_font": cjk_font,
        },
        "cad_modules": cad_mods,
        "occt_modules": occt_mods,
        "blender_info": bl_info,
        "capabilities": caps,
        "missing": missing,
    }


def _ensure_uv(log: list[str]) -> str | None:
    uv = env_paths.find_uv()
    if uv:
        return uv
    log.append("uv not found -> attempting `python -m pip install --user uv`")
    rc, _, err = _run([sys.executable, "-m", "pip", "install", "--user", "uv"], timeout=180)
    if rc == 0:
        uv = env_paths.find_uv()
        if uv:
            log.append(f"uv installed: {uv}")
            return uv
    log.append(f"uv pip fallback skipped/failed ({err[:120]}); using stdlib venv+pip")
    return None


def _ensure_venv_packages(
    venv_dir: Path,
    packages: list[str],
    uv: str | None,
    mirror_url: str | None,
    log: list[str],
) -> Path:
    py = venv_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not py.exists():
        venv_dir.parent.mkdir(parents=True, exist_ok=True)
        if uv:
            rc, _, err = _run([uv, "venv", "--python", "3.12", str(venv_dir)], timeout=180)
            if rc != 0:
                log.append(f"uv venv 3.12 fallback ({err[:80]}), using system python -m venv")
                _run([sys.executable, "-m", "venv", str(venv_dir)], timeout=120)
        else:
            rc, _, err = _run([sys.executable, "-m", "venv", str(venv_dir)], timeout=120)
            if rc != 0:
                raise RuntimeError(f"venv creation failed at {venv_dir}: {err}")
    if uv:
        cmd = [uv, "pip", "install", "--python", str(py)]
        if mirror_url:
            cmd.extend(["--default-index", mirror_url])
        cmd.extend(packages)
    else:
        cmd = [str(py), "-m", "pip", "install", "--upgrade"]
        if mirror_url:
            cmd.extend(["-i", mirror_url])
        cmd.extend(packages)
    rc, _, err = _run(cmd, timeout=600)
    if rc != 0:
        raise RuntimeError(f"pip install failed for {venv_dir}: {err[-300:]}")
    log.append(f"Installed {len(packages)} packages into {venv_dir}")
    return py


def _try_install_blender(log: list[str]) -> str | None:
    sys_name = platform.system()
    if sys_name == "Windows" and shutil.which("winget"):
        log.append("Installing Blender via winget (BlenderFoundation.Blender)...")
        rc, _, err = _run(
            ["winget", "install", "--id", "BlenderFoundation.Blender", "-e", "--accept-package-agreements", "--accept-source-agreements"],
            timeout=600,
        )
        if rc != 0:
            log.append(f"winget Blender note: {err[-160:]}")
    elif sys_name == "Darwin" and shutil.which("brew"):
        log.append("Installing Blender via Homebrew (--cask blender)...")
        _run(["brew", "install", "--cask", "blender"], timeout=600)
    else:
        log.append("Auto-install Blender unsupported on this OS; download from https://www.blender.org/download/")
    return env_paths.find_blender()


def _ensure_blender_extensions(blender_exe: str, want_exts: list[str], log: list[str]) -> None:
    info = _probe_blender_info(blender_exe)
    need = [e for e in want_exts if not info.get("mpfb" if e == "mpfb" else e)]
    if not need:
        log.append(f"Blender extensions already ready: {want_exts}")
        return
    _run([blender_exe, "--online-mode", "--command", "extension", "sync"], timeout=120)
    rc, out, err = _run([blender_exe, "--online-mode", "--command", "extension", "install", "-e", ",".join(need)], timeout=240)
    if rc == 0:
        log.append(f"Installed Blender extensions: {need}")
    else:
        log.append(f"Blender extension install warning: {(err or out)[-200:]}")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="Check & auto-install modeling-3d-pipeline prerequisites and cache stamp.")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Inspect environment only (read-only)")
    mode.add_argument("--auto", action="store_true", help="Auto-install missing Python/OCCT/Blender extensions & write .env_ready.json")
    mode.add_argument("--recheck", action="store_true", help="Re-probe environment and overwrite scripts/.env_ready.json")
    ap.add_argument("--cad-dir", default=str(env_paths.DEFAULT_CAD_VENV), help="Target venv dir for core CAD/QA packages")
    ap.add_argument("--occt-dir", default=str(env_paths.DEFAULT_OCCT_VENV), help="Target venv dir for build123d OCCT")
    ap.add_argument("--skip-occt", action="store_true", help="Skip installing build123d (~180 MB download)")
    ap.add_argument("--skip-blender-ext", action="store_true", help="Skip installing mpfb/vrm Blender extensions")
    ap.add_argument("--install-blender", action="store_true", help="Attempt OS package manager Blender install if missing")
    ap.add_argument("--mirror", default="", help="Optional PyPI index URL (e.g. https://pypi.tuna.tsinghua.edu.cn/simple)")
    ap.add_argument("--write-stamp", action="store_true", help="Also write scripts/.env_ready.json after --check")
    args = ap.parse_args()

    if args.check or args.recheck:
        state = detect_all()
        if args.recheck or args.write_stamp:
            env_paths.ENV_READY_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            state["stamp_written"] = str(env_paths.ENV_READY_FILE)
        print(json.dumps(state, ensure_ascii=False, indent=2))
        return 0 if state["status"] in ("ready", "partial") else 1

    # --auto
    log: list[str] = []
    state = detect_all()
    if state["status"] == "ready" and state["occt_modules"].get("build123d") and state["capabilities"]["mpfb2_human"]:
        env_paths.ENV_READY_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        state["bootstrap_log"] = ["All prerequisites already present; cached .env_ready.json updated."]
        print(json.dumps(state, ensure_ascii=False, indent=2))
        return 0

    uv = _ensure_uv(log)
    mirror = args.mirror.strip() or None

    if not state["capabilities"]["mesh_qa_dfm_ingest"] or not state["capabilities"]["unified_cad_mcp"]:
        _ensure_venv_packages(Path(args.cad_dir).expanduser(), CORE_CAD_PACKAGES, uv, mirror, log)

    if not args.skip_occt and not state["capabilities"]["occt_step_cad"]:
        _ensure_venv_packages(Path(args.occt_dir).expanduser(), OCCT_PACKAGES, uv, mirror, log)

    blender_exe = state["paths"].get("blender")
    if not blender_exe and args.install_blender:
        blender_exe = _try_install_blender(log)

    if blender_exe and not args.skip_blender_ext:
        _ensure_blender_extensions(blender_exe, ["mpfb", "vrm"], log)

    final_state = detect_all()
    final_state["bootstrap_log"] = log
    env_paths.ENV_READY_FILE.write_text(json.dumps(final_state, ensure_ascii=False, indent=2), encoding="utf-8")
    final_state["stamp_written"] = str(env_paths.ENV_READY_FILE)
    print(json.dumps(final_state, ensure_ascii=False, indent=2))
    return 0 if final_state["status"] in ("ready", "partial") else 1


if __name__ == "__main__":
    raise SystemExit(main())
