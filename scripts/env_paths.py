#!/usr/bin/env python3
"""Portable cross-platform path & runtime resolver for modeling-3d-pipeline.

Priority order (fast, deterministic, zero network calls):
  1. Explicit environment variables:
     MODELING_CAD_PY, MODELING_OCCT_PY, MODELING_BLENDER_EXE,
     MODELING_BOB_BIN, SCULTA_TOOLS_DIR
  2. Cached readiness stamp: scripts/.env_ready.json (written once by bootstrap_env.py)
  3. Standard OS / user-home installs (~/.local/share/..., Program Files, etc.)
"""
from __future__ import annotations

import json
import os
import platform
import shutil
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPTS_DIR.parent
ENV_READY_FILE = SCRIPTS_DIR / ".env_ready.json"
DEFAULT_CAD_VENV = Path.home() / ".local" / "share" / "modeling-3d-cad" / ".venv"
LEGACY_SCULTA_DIR = Path.home() / ".local" / "share" / "sculta-rattle"
DEFAULT_OCCT_VENV = Path.home() / ".local" / "share" / "cad-occt" / ".venv"


def _venv_python(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def read_env_ready() -> dict[str, Any]:
    if os.environ.get("MODELING_IGNORE_ENV_STAMP") == "1":
        return {}
    if ENV_READY_FILE.exists():
        try:
            data = json.loads(ENV_READY_FILE.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def find_uv() -> str | None:
    p = shutil.which("uv")
    if p:
        return p
    for cand in (
        Path.home() / ".local" / "bin" / ("uv.exe" if os.name == "nt" else "uv"),
        Path.home() / ".cargo" / "bin" / ("uv.exe" if os.name == "nt" else "uv"),
    ):
        if cand.exists():
            return str(cand)
    return None


def find_cad_python() -> str | None:
    env_p = os.environ.get("MODELING_CAD_PY")
    if env_p and Path(env_p).exists():
        return str(Path(env_p))
    cached = (read_env_ready().get("paths") or {}).get("cad_python")
    if cached and Path(cached).exists():
        return cached
    for venv in (DEFAULT_CAD_VENV, LEGACY_SCULTA_DIR / ".venv"):
        py = _venv_python(venv)
        if py.exists():
            return str(py)
    return None


def find_occt_python() -> str | None:
    env_p = os.environ.get("MODELING_OCCT_PY")
    if env_p and Path(env_p).exists():
        return str(Path(env_p))
    cached = (read_env_ready().get("paths") or {}).get("occt_python")
    if cached and Path(cached).exists():
        return cached
    py = _venv_python(DEFAULT_OCCT_VENV)
    return str(py) if py.exists() else None


def find_blender() -> str | None:
    env_b = os.environ.get("MODELING_BLENDER_EXE")
    if env_b and Path(env_b).exists():
        return str(Path(env_b))
    cached = (read_env_ready().get("paths") or {}).get("blender")
    if cached and Path(cached).exists():
        return cached
    which_b = shutil.which("blender")
    if which_b:
        return which_b

    sys_name = platform.system()
    candidates: list[Path] = []
    if sys_name == "Windows":
        for drive in ("C:", "D:", "E:"):
            pf = Path(f"{drive}/Program Files/Blender Foundation")
            if pf.exists():
                candidates.extend(sorted(pf.glob("Blender*/blender.exe"), reverse=True))
            root = Path(f"{drive}/")
            if root.exists():
                candidates.extend(sorted(root.glob("blender-*/blender.exe"), reverse=True))
                candidates.extend(sorted(root.glob("Blender*/blender.exe"), reverse=True))
        candidates.append(Path.home() / "scoop/apps/blender/current/blender.exe")
    elif sys_name == "Darwin":
        candidates.append(Path("/Applications/Blender.app/Contents/MacOS/Blender"))
        candidates.append(Path.home() / "Applications/Blender.app/Contents/MacOS/Blender")
    else:
        for p in ("/usr/bin/blender", "/usr/local/bin/blender", "/snap/bin/blender"):
            candidates.append(Path(p))
        candidates.append(Path.home() / ".local/bin/blender")

    for c in candidates:
        if c.exists():
            return str(c)
    return None


def find_blender_python(blender_exe: str | None = None) -> str | None:
    b = blender_exe or find_blender()
    if not b:
        return None
    bp = Path(b).resolve()
    patterns = (
        ["*/python/bin/python.exe", "*/python/bin/python3*"]
        if os.name == "nt"
        else ["*/python/bin/python3*", "../Resources/*/python/bin/python3*"]
    )
    for pat in patterns:
        hits = sorted(bp.parent.glob(pat), reverse=True)
        for h in hits:
            if h.is_file():
                return str(h)
    return None


def find_bob() -> str | None:
    env_b = os.environ.get("MODELING_BOB_BIN") or os.environ.get("BOB")
    if env_b and Path(env_b).exists():
        return str(Path(env_b))
    cached = (read_env_ready().get("paths") or {}).get("bob")
    if cached and Path(cached).exists():
        return cached
    for name in ("bob.cmd", "bob"):
        w = shutil.which(name)
        if w:
            return w
    for cand in (
        Path.home() / ".local" / "bin" / "bob.cmd",
        Path.home() / ".local" / "bin" / "bob",
        Path("/usr/local/bin/bob"),
    ):
        if cand.exists():
            return str(cand)
    return None


def find_sculta_tools_dir() -> Path | None:
    env_s = os.environ.get("SCULTA_TOOLS_DIR")
    if env_s and Path(env_s).is_dir():
        return Path(env_s)
    tdir = LEGACY_SCULTA_DIR / "tools"
    return tdir if tdir.is_dir() else None


def find_cjk_font() -> str | None:
    candidates = [
        Path("C:/Windows/Fonts/msyh.ttc"),
        Path("C:/Windows/Fonts/simhei.ttf"),
        Path("C:/Windows/Fonts/NotoSansSC-VF.ttf"),
        Path("/System/Library/Fonts/PingFang.ttc"),
        Path("/System/Library/Fonts/STHeiti Light.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
    ]
    for p in candidates:
        if p.exists():
            return str(p)
    return None


if __name__ == "__main__":
    import json as _json
    print(_json.dumps({
        "skill_root": str(SKILL_ROOT),
        "uv": find_uv(),
        "cad_python": find_cad_python(),
        "occt_python": find_occt_python(),
        "blender": find_blender(),
        "blender_python": find_blender_python(),
        "bob": find_bob(),
        "sculta_tools_dir": str(find_sculta_tools_dir()) if find_sculta_tools_dir() else None,
        "cjk_font": find_cjk_font(),
    }, ensure_ascii=False, indent=2))
