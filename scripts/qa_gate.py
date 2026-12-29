#!/usr/bin/env python3
"""Zero-Token Deterministic 3D QA Gate, Contact Sheet Stitcher & Modular Contract Verifier.

Pure Python stdlib + numpy only (runs inside Blender's bundled Python with zero GPU wait).

Subcommands:
  check     Validate .pipe / .glb / .3mf / .stl / .obj / .fbx / .mp4 / .gif / .png / .svg / .dxf / .pdf
  sheet     Stitch 1-9 PNG renders into one labeled contact sheet PNG (for isolated flash QA)
  contract  Verify module bounding envelopes & inter-module seams against assembly_contract.json
"""

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from types import SimpleNamespace
import xml.etree.ElementTree as ET
import zipfile
import zlib

import numpy as np

try:
    from PIL import Image as _PILImage
except Exception:
    _PILImage = None

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SUPPORTED_EXTS = {
    ".pipe", ".glb", ".3mf", ".stl", ".obj", ".fbx",
    ".mp4", ".gif", ".png", ".svg", ".dxf", ".pdf",
}
PNG_SIG = b"\x89PNG\r\n\x1a\n"
SCULTA_OBJ_MAX_BYTES = 16 * 1024 * 1024  # 16 MiB
DEFAULT_BACKDROP_NAMES = {
    "ground", "floor", "backdrop", "plane", "cyclorama", "studio_floor", "bg_plane", "sweep"
}
WHITE_HINT_WORDS = {
    "white", "ceramic", "porcelain", "plaster", "glass", "snow", "paper", "chalk", "ivory", "milk", "marble"
}
BG_RGB = (24, 26, 32)
SEP_RGB = (12, 13, 16)

# 5x7 crisp uppercase bitmap font (each glyph: 7 strings of length 5)
FONT_5X7 = {
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "B": ["11110", "10001", "10001", "11110", "10001", "10001", "11110"],
    "C": ["01111", "10000", "10000", "10000", "10000", "10000", "01111"],
    "D": ["11110", "10001", "10001", "10001", "10001", "10001", "11110"],
    "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
    "F": ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
    "G": ["01111", "10000", "10000", "10111", "10001", "10001", "01110"],
    "H": ["10001", "10001", "10001", "11111", "10001", "10001", "10001"],
    "I": ["01110", "00100", "00100", "00100", "00100", "00100", "01110"],
    "J": ["00111", "00010", "00010", "00010", "10010", "10010", "01100"],
    "K": ["10001", "10010", "10100", "11000", "10100", "10010", "10001"],
    "L": ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
    "M": ["10001", "11011", "10101", "10101", "10001", "10001", "10001"],
    "N": ["10001", "11001", "10101", "10011", "10001", "10001", "10001"],
    "O": ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
    "P": ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
    "Q": ["01110", "10001", "10001", "10001", "10101", "10010", "01101"],
    "R": ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
    "S": ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
    "T": ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
    "U": ["10001", "10001", "10001", "10001", "10001", "10001", "01110"],
    "V": ["10001", "10001", "10001", "10001", "10001", "01010", "00100"],
    "W": ["10001", "10001", "10001", "10101", "10101", "11011", "10001"],
    "X": ["10001", "10001", "01010", "00100", "01010", "10001", "10001"],
    "Y": ["10001", "10001", "01010", "00100", "00100", "00100", "00100"],
    "Z": ["11111", "00001", "00010", "00100", "01000", "10000", "11111"],
    "0": ["01110", "10001", "10011", "10101", "11001", "10001", "01110"],
    "1": ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
    "2": ["01110", "10001", "00001", "00110", "01000", "10000", "11111"],
    "3": ["11110", "00001", "00001", "01110", "00001", "00001", "11110"],
    "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
    "5": ["11111", "10000", "10000", "11110", "00001", "00001", "11110"],
    "6": ["01110", "10000", "10000", "11110", "10001", "10001", "01110"],
    "7": ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
    "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
    "9": ["01110", "10001", "10001", "01111", "00001", "00001", "01110"],
    " ": ["00000", "00000", "00000", "00000", "00000", "00000", "00000"],
    "_": ["00000", "00000", "00000", "00000", "00000", "00000", "11111"],
    "-": ["00000", "00000", "00000", "11111", "00000", "00000", "00000"],
    ":": ["00000", "00100", "00100", "00000", "00100", "00100", "00000"],
    ".": ["00000", "00000", "00000", "00000", "00000", "01100", "01100"],
    "/": ["00001", "00010", "00010", "00100", "01000", "01000", "10000"],
    "(": ["00010", "00100", "01000", "01000", "01000", "00100", "00010"],
    ")": ["01000", "00100", "00010", "00010", "00010", "00100", "01000"],
}


# ---------------------------------------------------------------------------
# Pure Python + NumPy PNG Codec, Resizer & Bitmap Labeler
# ---------------------------------------------------------------------------

def read_png(path: str) -> np.ndarray:
    """Decode 8-bit or 16-bit non-interlaced PNG (gray, gray+A, RGB, RGBA) into (H, W, 3) uint8 RGB.

    Uses Pillow C fast path (~6x faster on 1080p) when available, with pure-NumPy fallback for Blender Python.
    """
    if _PILImage is not None:
        with open(path, "rb") as _fh:
            if _fh.read(8) != PNG_SIG:
                raise ValueError("invalid_png_signature")
        with _PILImage.open(path) as im:
            im.load()
            if im.mode == "RGB":
                return np.asarray(im, dtype=np.uint8)
            if im.mode in ("RGBA", "LA", "PA"):
                rgba = im.convert("RGBA")
                bg = _PILImage.new("RGBA", rgba.size, (*BG_RGB, 255))
                return np.asarray(_PILImage.alpha_composite(bg, rgba).convert("RGB"), dtype=np.uint8)
            if im.mode in ("I;16", "I;16B", "I"):
                g16 = np.asarray(im, dtype=np.uint16)
                g8 = (g16 >> 8).astype(np.uint8)
                return np.repeat(g8[:, :, None], 3, axis=2)
            return np.asarray(im.convert("RGB"), dtype=np.uint8)

    with open(path, "rb") as f:
        data = f.read()
    if data[:8] != PNG_SIG:
        raise ValueError("invalid_png_signature")

    pos = 8
    ihdr = None
    idat_parts = []
    data_len = len(data)
    while pos + 8 <= data_len:
        clen, ctype = struct.unpack_from(">I4s", data, pos)
        pos += 8
        chunk_data = data[pos:pos + clen]
        pos += clen + 4  # skip CRC
        if ctype == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", chunk_data)
        elif ctype == b"IDAT":
            idat_parts.append(chunk_data)
        elif ctype == b"IEND":
            break

    if ihdr is None:
        raise ValueError("missing_ihdr")
    w, h, bit_depth, color_type, compression, flt_method, interlace = ihdr
    if bit_depth not in (8, 16):
        raise ValueError(f"unsupported_bit_depth:{bit_depth}")
    if color_type not in (0, 2, 4, 6):
        raise ValueError(f"unsupported_color_type:{color_type}")
    if compression != 0 or flt_method != 0 or interlace != 0:
        raise ValueError(f"unsupported_png_encoding:comp={compression},flt={flt_method},il={interlace}")
    if not idat_parts:
        raise ValueError("missing_idat")

    channels_map = {0: 1, 2: 3, 4: 2, 6: 4}
    channels = channels_map[color_type]
    bpp = channels * (bit_depth // 8)
    stride = w * bpp
    raw = zlib.decompress(b"".join(idat_parts))
    expected = h * (stride + 1)
    if len(raw) < expected:
        raise ValueError(f"truncated_idat:{len(raw)}<{expected}")

    arr = np.frombuffer(raw, dtype=np.uint8, count=expected).reshape(h, stride + 1)
    fts = arr[:, 0]
    bad_ft = fts[fts > 4]
    if bad_ft.size:
        raise ValueError(f"invalid_png_filter:{int(bad_ft[0])}")

    if not np.any((fts == 3) | (fts == 4)):
        pix = arr[:, 1:].reshape(h, w, bpp)
        out_u8 = np.empty((h, w, bpp), dtype=np.uint8)
        prev_row = np.zeros((w, bpp), dtype=np.int16)
        for y in range(h):
            ft = int(fts[y])
            row = pix[y].astype(np.int16)
            if ft == 0:
                recon = row
            elif ft == 1:
                recon = np.cumsum(row, axis=0, dtype=np.int16) & 0xFF
            else:  # ft == 2
                recon = (row + prev_row) & 0xFF
            out_u8[y] = recon.astype(np.uint8)
            prev_row = recon
    else:
        pix_flat = np.zeros((h + 1, w + 1, bpp), dtype=np.int16)
        pix_flat[1:, 1:] = arr[:, 1:].reshape(h, w, bpp)
        pix_f = pix_flat.reshape((h + 1) * (w + 1), bpp)
        out = np.zeros((h + 1, w + 1, bpp), dtype=np.int16)
        out_flat = out.reshape((h + 1) * (w + 1), bpp)
        step = w
        w1 = w + 1
        for k in range(h + w - 1):
            y0 = 0 if k < w else k - w + 1
            y1 = k if k < h else h - 1
            x0 = k - y0
            so = (y0 + 1) * w1 + (x0 + 1)
            eo = so + (y1 - y0 + 1) * step
            ft = fts[y0:y1 + 1]
            r = pix_f[so:eo:step]
            a = out_flat[so - 1:eo - 1:step]
            b = out_flat[so - w1:eo - w1:step]
            c = out_flat[so - w1 - 1:eo - w1 - 1:step]
            pred = np.zeros_like(r)
            m1 = (ft == 1)
            m2 = (ft == 2)
            m3 = (ft == 3)
            m4 = (ft == 4)
            if m1.any():
                pred[m1] = a[m1]
            if m2.any():
                pred[m2] = b[m2]
            if m3.any():
                pred[m3] = (a[m3] + b[m3]) >> 1
            if m4.any():
                am, bm, cm = a[m4], b[m4], c[m4]
                pa = np.abs(bm - cm)
                pb = np.abs(am - cm)
                pc = np.abs(am + bm - 2 * cm)
                pred[m4] = np.where((pa <= pb) & (pa <= pc), am, np.where(pb <= pc, bm, cm))
            out_flat[so:eo:step] = (r + pred) & 0xFF
        out_u8 = out[1:, 1:].astype(np.uint8)

    if bit_depth == 16:
        img16 = np.ascontiguousarray(out_u8).view(np.dtype(">u2")).reshape(h, w, channels)
        if color_type == 0:
            return np.repeat((img16 >> 8).astype(np.uint8), 3, axis=2)
        if color_type == 2:
            return (img16 >> 8).astype(np.uint8)
        if color_type == 4:
            gray = img16[:, :, 0:1].astype(np.float32) / 257.0
            alpha = img16[:, :, 1:2].astype(np.float32) / 65535.0
            bg = np.array(BG_RGB, dtype=np.float32).reshape(1, 1, 3)
            return np.clip(gray * alpha + bg * (1.0 - alpha), 0, 255).astype(np.uint8)
        rgb = img16[:, :, :3].astype(np.float32) / 257.0
        alpha = img16[:, :, 3:4].astype(np.float32) / 65535.0
        bg = np.array(BG_RGB, dtype=np.float32).reshape(1, 1, 3)
        return np.clip(rgb * alpha + bg * (1.0 - alpha), 0, 255).astype(np.uint8)

    img = out_u8.reshape((h, w, channels))
    if color_type == 0:
        return np.repeat(img, 3, axis=2)
    if color_type == 2:
        return img
    if color_type == 4:
        gray = img[:, :, 0:1].astype(np.float32)
        alpha = img[:, :, 1:2].astype(np.float32) / 255.0
        bg = np.array(BG_RGB, dtype=np.float32).reshape(1, 1, 3)
        return np.clip(gray * alpha + bg * (1.0 - alpha), 0, 255).astype(np.uint8)
    # RGBA (color_type == 6): composite onto dark matte background
    rgb = img[:, :, :3].astype(np.float32)
    alpha = img[:, :, 3:4].astype(np.float32) / 255.0
    bg = np.array(BG_RGB, dtype=np.float32).reshape(1, 1, 3)
    return np.clip(rgb * alpha + bg * (1.0 - alpha), 0, 255).astype(np.uint8)


def write_png(path: str, rgb: np.ndarray) -> None:
    """Encode (H, W, 3) uint8 RGB array to PNG."""
    arr = np.ascontiguousarray(rgb, dtype=np.uint8)
    h, w, c = arr.shape
    if c != 3:
        raise ValueError(f"expected_rgb_3_channels,got_{c}")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if _PILImage is not None:
        _PILImage.fromarray(arr, mode="RGB").save(path, format="PNG", compress_level=4)
        return
    # Prepend filter byte 0 to each scanline
    filtered = np.empty((h, w * 3 + 1), dtype=np.uint8)
    filtered[:, 0] = 0
    filtered[:, 1:] = arr.reshape(h, w * 3)
    idat = zlib.compress(filtered.tobytes(), level=6)

    def chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    with open(path, "wb") as f:
        f.write(PNG_SIG)
        f.write(chunk(b"IHDR", ihdr))
        f.write(chunk(b"IDAT", idat))
        f.write(chunk(b"IEND", b""))


def _resize_rgb(img: np.ndarray, new_w: int, new_h: int) -> np.ndarray:
    """Vectorized area/bilinear resize (or PIL Lanczos when available) for (H, W, 3) uint8 RGB."""
    sh, sw, _ = img.shape
    new_w = max(1, int(new_w))
    new_h = max(1, int(new_h))
    if sw == new_w and sh == new_h:
        return img.copy()
    if _PILImage is not None:
        resamp = getattr(getattr(_PILImage, "Resampling", _PILImage), "LANCZOS", 1)
        return np.asarray(_PILImage.fromarray(img, mode="RGB").resize((new_w, new_h), resamp), dtype=np.uint8)

    src = img.astype(np.float32)
    # Pre-downsample via block average when shrinking by >2x to avoid aliasing
    while src.shape[0] > new_h * 2 and src.shape[1] > new_w * 2:
        hh = (src.shape[0] // 2) * 2
        ww = (src.shape[1] // 2) * 2
        src = src[:hh, :ww].reshape(hh // 2, 2, ww // 2, 2, 3).mean(axis=(1, 3))

    sh, sw, _ = src.shape
    ys = np.linspace(0, sh - 1, new_h, dtype=np.float32)
    xs = np.linspace(0, sw - 1, new_w, dtype=np.float32)
    y0 = np.floor(ys).astype(np.int32)
    x0 = np.floor(xs).astype(np.int32)
    y1 = np.minimum(y0 + 1, sh - 1)
    x1 = np.minimum(x0 + 1, sw - 1)
    wy = (ys - y0).reshape(-1, 1, 1)
    wx = (xs - x0).reshape(1, -1, 1)

    top = src[y0][:, x0] * (1.0 - wx) + src[y0][:, x1] * wx
    bot = src[y1][:, x0] * (1.0 - wx) + src[y1][:, x1] * wx
    return np.clip(top * (1.0 - wy) + bot * wy, 0, 255).astype(np.uint8)


def resize_rgb_letterbox(img: np.ndarray, target_w: int, target_h: int, bg=BG_RGB) -> np.ndarray:
    """Aspect-preserving resize centered on a dark matte canvas."""
    sh, sw, _ = img.shape
    scale = min(target_w / max(1, sw), target_h / max(1, sh))
    nw = max(1, min(target_w, int(round(sw * scale))))
    nh = max(1, min(target_h, int(round(sh * scale))))
    resized = _resize_rgb(img, nw, nh)
    canvas = np.empty((target_h, target_w, 3), dtype=np.uint8)
    canvas[:, :] = bg
    oy = (target_h - nh) // 2
    ox = (target_w - nw) // 2
    canvas[oy:oy + nh, ox:ox + nw] = resized
    return canvas


def _sanitize_label(text: str, max_len: int = 24) -> str:
    s = text.upper()
    s = re.sub(r"[^A-Z0-9 _\-:./()]", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return (s or "VIEW")[:max_len]


def draw_label(canvas: np.ndarray, x: int, y: int, text: str, scale: int = 2) -> None:
    """Draw dark translucent header bar + crisp 5x7 ASCII bitmap text onto canvas."""
    label = _sanitize_label(text, max_len=28)
    h, w, _ = canvas.shape
    pad = 4 * scale // 2 + 3
    text_w = len(label) * 6 * scale - scale
    text_h = 7 * scale
    bx0 = max(0, x)
    by0 = max(0, y)
    bx1 = min(w, bx0 + text_w + pad * 2)
    by1 = min(h, by0 + text_h + pad * 2)
    if bx1 > bx0 and by1 > by0:
        # Dark semi-opaque bar
        region = canvas[by0:by1, bx0:bx1].astype(np.float32)
        bar_bg = np.array((16, 18, 22), dtype=np.float32)
        canvas[by0:by1, bx0:bx1] = np.clip(region * 0.25 + bar_bg * 0.75, 0, 255).astype(np.uint8)

    cx = bx0 + pad
    cy = by0 + pad
    fg = (242, 245, 250)
    for ch in label:
        glyph = FONT_5X7.get(ch, FONT_5X7[" "])
        for ry, row in enumerate(glyph):
            py0 = cy + ry * scale
            py1 = min(h, py0 + scale)
            if py0 >= h:
                continue
            for rx, bit in enumerate(row):
                if bit == "1":
                    px0 = cx + rx * scale
                    px1 = min(w, px0 + scale)
                    if px0 < w:
                        canvas[py0:py1, px0:px1] = fg
        cx += 6 * scale


# ---------------------------------------------------------------------------
# Geometry & Format Helpers
# ---------------------------------------------------------------------------

def _find_bob():
    try:
        sd = os.path.dirname(os.path.abspath(__file__))
        if sd not in sys.path:
            sys.path.insert(0, sd)
        import env_paths as _ep
        found = _ep.find_bob()
        if found:
            return found
    except Exception:
        pass
    return shutil.which("bob.cmd") or shutil.which("bob")


def _run_bob_eval(path: str, visibility: bool = False):
    bob = _find_bob()
    if not bob:
        raise RuntimeError("bob_cli_not_found")
    cmd = [bob, "eval", "--json"]
    if visibility:
        cmd.append("--visibility")
    cmd.append(os.path.abspath(path))
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    raw = (proc.stdout or "").strip()
    if not raw:
        raise RuntimeError(f"bob_empty_output(rc={proc.returncode}): {(proc.stderr or '').strip()[:240]}")
    # Take last JSON line if any log chatter preceded it
    data = None
    for line in reversed(raw.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                data = json.loads(line)
                break
            except Exception:
                continue
    if data is None:
        raise RuntimeError(f"bob_invalid_json(rc={proc.returncode}): {raw[:240]}")
    return data


def _read_glb_json(path: str):
    with open(path, "rb") as f:
        header = f.read(12)
        if len(header) < 12:
            raise ValueError("glb_truncated_header")
        magic, version, total_len = struct.unpack("<III", header)
        if magic != 0x46546C67:
            raise ValueError(f"invalid_glb_magic:0x{magic:08x}")
        if version != 2:
            raise ValueError(f"unsupported_glb_version:{version}")
        chdr = f.read(8)
        if len(chdr) < 8:
            raise ValueError("glb_missing_json_chunk")
        clen, ctype = struct.unpack("<II", chdr)
        if ctype != 0x4E4F534A:
            raise ValueError(f"glb_first_chunk_not_json:0x{ctype:08x}")
        jbytes = f.read(clen)
    return json.loads(jbytes.decode("utf-8"))


def _glb_node_matrix(node: dict) -> np.ndarray:
    if "matrix" in node and len(node["matrix"]) == 16:
        # glTF stores column-major 4x4
        return np.array(node["matrix"], dtype=np.float64).reshape(4, 4).T
    t = node.get("translation", [0.0, 0.0, 0.0])
    s = node.get("scale", [1.0, 1.0, 1.0])
    q = node.get("rotation", [0.0, 0.0, 0.0, 1.0])
    x, y, z, w = q
    rot = np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w), 0],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w), 0],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y), 0],
        [0, 0, 0, 1],
    ], dtype=np.float64)
    sc = np.diag([s[0], s[1], s[2], 1.0])
    tr = np.eye(4, dtype=np.float64)
    tr[:3, 3] = t
    return tr @ rot @ sc


def _glb_bounds_and_tris(gltf: dict):
    accessors = gltf.get("accessors", [])
    meshes = gltf.get("meshes", [])
    nodes = gltf.get("nodes", [])

    tris = 0
    for m in meshes:
        for prim in m.get("primitives", []):
            if "indices" in prim:
                idx = prim["indices"]
                if 0 <= idx < len(accessors):
                    tris += accessors[idx].get("count", 0) // 3
            else:
                pos_idx = prim.get("attributes", {}).get("POSITION")
                if pos_idx is not None and 0 <= pos_idx < len(accessors):
                    tris += accessors[pos_idx].get("count", 0) // 3

    bmin = np.array([math.inf, math.inf, math.inf], dtype=np.float64)
    bmax = np.array([-math.inf, -math.inf, -math.inf], dtype=np.float64)

    def apply_mesh(mesh_idx: int, mat: np.ndarray):
        nonlocal bmin, bmax
        if not (0 <= mesh_idx < len(meshes)):
            return
        for prim in meshes[mesh_idx].get("primitives", []):
            pos_idx = prim.get("attributes", {}).get("POSITION")
            if pos_idx is None or not (0 <= pos_idx < len(accessors)):
                continue
            acc = accessors[pos_idx]
            lo, hi = acc.get("min"), acc.get("max")
            if not (lo and hi and len(lo) == 3 and len(hi) == 3):
                continue
            corners = np.array([
                [lo[0], lo[1], lo[2], 1.0],
                [hi[0], lo[1], lo[2], 1.0],
                [lo[0], hi[1], lo[2], 1.0],
                [hi[0], hi[1], lo[2], 1.0],
                [lo[0], lo[1], hi[2], 1.0],
                [hi[0], lo[1], hi[2], 1.0],
                [lo[0], hi[1], hi[2], 1.0],
                [hi[0], hi[1], hi[2], 1.0],
            ], dtype=np.float64)
            transformed = (mat @ corners.T).T[:, :3]
            bmin = np.minimum(bmin, transformed.min(axis=0))
            bmax = np.maximum(bmax, transformed.max(axis=0))

    # Walk scenes if present, else iterate meshes with identity
    scenes = gltf.get("scenes", [])
    visited = False
    if scenes and nodes:
        scene_idx = gltf.get("scene", 0)
        root_nodes = scenes[scene_idx].get("nodes", []) if 0 <= scene_idx < len(scenes) else []
        def walk(ni: int, parent: np.ndarray):
            nonlocal visited
            if not (0 <= ni < len(nodes)):
                return
            nd = nodes[ni]
            cur = parent @ _glb_node_matrix(nd)
            if "mesh" in nd:
                apply_mesh(nd["mesh"], cur)
                visited = True
            for ci in nd.get("children", []):
                walk(ci, cur)
        for rn in root_nodes:
            walk(rn, np.eye(4, dtype=np.float64))
    if not visited:
        for mi in range(len(meshes)):
            apply_mesh(mi, np.eye(4, dtype=np.float64))

    if not np.all(np.isfinite(bmin)):
        return None, None, tris
    return bmin.tolist(), bmax.tolist(), tris


def _parse_3mf(path: str):
    if not zipfile.is_zipfile(path):
        raise ValueError("invalid_3mf_zip")
    with zipfile.ZipFile(path, "r") as zf:
        names = zf.namelist()
        model_name = None
        for n in names:
            if n.lower().replace("\\", "/") == "3d/3dmodel.model":
                model_name = n
                break
        if model_name is None:
            for n in names:
                if n.lower().endswith(".model"):
                    model_name = n
                    break
        if model_name is None:
            raise ValueError("missing_3mf_model_xml")
        xml_bytes = zf.read(model_name)

    root = ET.fromstring(xml_bytes)
    unit = root.attrib.get("unit", "millimeter")
    n_objects = 0
    n_verts = 0
    n_tris = 0
    bmin = [math.inf, math.inf, math.inf]
    bmax = [-math.inf, -math.inf, -math.inf]

    for elem in root.iter():
        tag = elem.tag.split("}")[-1]
        if tag == "object":
            n_objects += 1
        elif tag == "vertex":
            n_verts += 1
            x = float(elem.attrib["x"])
            y = float(elem.attrib["y"])
            z = float(elem.attrib["z"])
            if x < bmin[0]: bmin[0] = x
            if y < bmin[1]: bmin[1] = y
            if z < bmin[2]: bmin[2] = z
            if x > bmax[0]: bmax[0] = x
            if y > bmax[1]: bmax[1] = y
            if z > bmax[2]: bmax[2] = z
        elif tag == "triangle":
            n_tris += 1

    if n_verts == 0:
        return unit, n_objects, 0, 0, None, None
    return unit, n_objects, n_verts, n_tris, bmin, bmax


def _parse_stl(path: str):
    fmt, n_tris, bmin, bmax, _ = _parse_stl_tris(path, collect_tris=False)
    return fmt, n_tris, bmin, bmax


def _parse_stl_tris(path: str, collect_tris: bool = False, max_collect: int = 250000):
    fsize = os.path.getsize(path)
    with open(path, "rb") as f:
        header = f.read(84)
        if len(header) >= 84:
            n_bin = struct.unpack_from("<I", header, 80)[0]
            if 84 + 50 * n_bin == fsize:
                if n_bin == 0:
                    return "binary", 0, None, None, None
                raw = f.read(50 * n_bin)
                dt = np.dtype([
                    ("normal", "<3f4"),
                    ("v0", "<3f4"),
                    ("v1", "<3f4"),
                    ("v2", "<3f4"),
                    ("attr", "<u2"),
                ])
                arr = np.frombuffer(raw, dtype=dt, count=n_bin)
                verts = np.vstack([arr["v0"], arr["v1"], arr["v2"]])
                tris_v = None
                if collect_tris and n_bin <= max_collect:
                    tris_v = np.stack([arr["v0"], arr["v1"], arr["v2"]], axis=1)
                return "binary", int(n_bin), verts.min(axis=0).tolist(), verts.max(axis=0).tolist(), tris_v

    # ASCII fallback
    n_tris = 0
    bmin = [math.inf, math.inf, math.inf]
    bmax = [-math.inf, -math.inf, -math.inf]
    has_v = False
    tri_pts = []
    cur_tri = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            s = line.strip()
            if s.startswith("facet normal"):
                n_tris += 1
                cur_tri = []
            elif s.startswith("vertex "):
                parts = s.split()
                if len(parts) >= 4:
                    x, y, z = float(parts[1]), float(parts[2]), float(parts[3])
                    has_v = True
                    if x < bmin[0]: bmin[0] = x
                    if y < bmin[1]: bmin[1] = y
                    if z < bmin[2]: bmin[2] = z
                    if x > bmax[0]: bmax[0] = x
                    if y > bmax[1]: bmax[1] = y
                    if z > bmax[2]: bmax[2] = z
                    if collect_tris and n_tris <= max_collect:
                        cur_tri.append((x, y, z))
                        if len(cur_tri) == 3:
                            tri_pts.append(cur_tri)
    tris_v = None
    if collect_tris and n_tris <= max_collect and len(tri_pts) == n_tris and n_tris > 0:
        tris_v = np.array(tri_pts, dtype=np.float32)
    return "ascii", n_tris, (bmin if has_v else None), (bmax if has_v else None), tris_v


def _analyze_stl_topology(tris_v: np.ndarray) -> dict:
    n_tris = tris_v.shape[0]
    e1 = tris_v[:, 1, :].astype(np.float64) - tris_v[:, 0, :].astype(np.float64)
    e2 = tris_v[:, 2, :].astype(np.float64) - tris_v[:, 0, :].astype(np.float64)
    cross = np.cross(e1, e2)
    area2_sq = np.einsum("ij,ij->i", cross, cross)
    degenerate_tris = int(np.sum(area2_sq <= 1e-24))

    verts = np.round(tris_v.reshape(-1, 3).astype(np.float64), 6) + 0.0
    v_void = np.ascontiguousarray(verts).view(np.dtype((np.void, 24))).ravel()
    _, inv = np.unique(v_void, return_inverse=True)
    vid = inv.reshape(n_tris, 3)

    edges = np.vstack([vid[:, [0, 1]], vid[:, [1, 2]], vid[:, [2, 0]]])
    edges_s = np.sort(edges, axis=1).astype(np.uint64)
    keys = (edges_s[:, 0] << np.uint64(32)) | edges_s[:, 1]
    _, counts = np.unique(keys, return_counts=True)
    boundary_edges = int(np.sum(counts == 1))
    non_manifold_edges = int(np.sum(counts > 2))
    return {
        "watertight": bool(n_tris > 0 and boundary_edges == 0 and non_manifold_edges == 0),
        "boundary_edges": boundary_edges,
        "non_manifold_edges": non_manifold_edges,
        "degenerate_tris": degenerate_tris,
    }


def _parse_obj(path: str):
    n_verts = 0
    n_tris = 0
    bmin = [math.inf, math.inf, math.inf]
    bmax = [-math.inf, -math.inf, -math.inf]
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("v "):
                parts = line.split()
                if len(parts) >= 4:
                    x, y, z = float(parts[1]), float(parts[2]), float(parts[3])
                    n_verts += 1
                    if x < bmin[0]: bmin[0] = x
                    if y < bmin[1]: bmin[1] = y
                    if z < bmin[2]: bmin[2] = z
                    if x > bmax[0]: bmax[0] = x
                    if y > bmax[1]: bmax[1] = y
                    if z > bmax[2]: bmax[2] = z
            elif line.startswith("f "):
                nv = len(line.split()) - 1
                if nv >= 3:
                    n_tris += nv - 2
    return n_verts, n_tris, (bmin if n_verts > 0 else None), (bmax if n_verts > 0 else None)


def _is_backdrop_name(name: str, ignore_set: set) -> bool:
    nl = name.lower()
    if nl in ignore_set or nl in DEFAULT_BACKDROP_NAMES:
        return True
    if "backdrop" in nl or "cyclorama" in nl:
        return True
    return False


# ---------------------------------------------------------------------------
# Subcommand: check
# ---------------------------------------------------------------------------

def _check_pipe(path: str, opts) -> dict:
    errors, warnings, metrics = [], [], {}
    with open(path, "rb") as f:
        raw = f.read()
    if raw.startswith(b"\xef\xbb\xbf"):
        errors.append("utf8_bom_detected")
        return {"file": path, "type": "pipe", "passed": False, "errors": errors, "warnings": warnings, "metrics": metrics}

    data = _run_bob_eval(path, visibility=True)
    if not data.get("ok"):
        errors.append(f"bob_eval_failed:{data.get('error', 'unknown')}")
        return {"file": path, "type": "pipe", "passed": False, "errors": errors, "warnings": warnings, "metrics": metrics}

    parts = data.get("parts", {})
    warnings.extend(data.get("warnings", []))
    metrics["elapsed_ms"] = data.get("elapsed_ms")
    metrics["part_count"] = len(parts)

    bmin = [math.inf, math.inf, math.inf]
    bmax = [-math.inf, -math.inf, -math.inf]
    non_wt = []
    for pname, info in parts.items():
        if not info.get("watertight", True):
            non_wt.append(pname)
        lo, hi = info.get("bbox_min"), info.get("bbox_max")
        if lo and hi:
            for k in range(3):
                if lo[k] < bmin[k]: bmin[k] = lo[k]
                if hi[k] > bmax[k]: bmax[k] = hi[k]
    if non_wt:
        errors.append(f"non_watertight_parts:{','.join(non_wt)}")

    if all(math.isfinite(x) for x in bmin):
        dims = [round(bmax[k] - bmin[k], 5) for k in range(3)]
        metrics["bbox_min"] = [round(x, 5) for x in bmin]
        metrics["bbox_max"] = [round(x, 5) for x in bmax]
        metrics["dims"] = dims
        if opts.require_grounded and abs(bmin[2]) > 0.01:
            errors.append(f"not_grounded:min_z={bmin[2]:.4f}")

    # Visibility & framing checks
    vis = data.get("visibility")
    if vis:
        vw, vh = vis.get("width", 0), vis.get("height", 0)
        vparts = vis.get("parts", {})
        ignore_set = {x.strip().lower() for x in (opts.ignore_parts or "").split(",") if x.strip()}
        ul, ut, ur, ub = vw, vh, 0, 0
        hidden_parts = []
        any_vis = False
        for pname in parts.keys():
            if _is_backdrop_name(pname, ignore_set):
                continue
            vp = vparts.get(pname, {})
            px = int(vp.get("visible_pixels", 0))
            if px < opts.min_vis_px:
                hidden_parts.append(f"{pname}({px}px)")
            bb = vp.get("visible_bbox_px")
            if px > 0 and bb and len(bb) == 4:
                any_vis = True
                ul = min(ul, bb[0])
                ut = min(ut, bb[1])
                ur = max(ur, bb[2])
                ub = max(ub, bb[3])
        if hidden_parts:
            errors.append(f"low_visibility_parts:{','.join(hidden_parts)}")
        if any_vis and vw > 0 and vh > 0:
            metrics["visible_union_px"] = [ul, ut, ur, ub]
            metrics["frame_size"] = [vw, vh]
            if ul <= 1 or ut <= 1 or ur >= vw - 1 or ub >= vh - 1:
                msg = f"frame_edge_crop:[{ul},{ut},{ur},{ub}]_in_{vw}x{vh}"
                if opts.allow_edge_crop:
                    warnings.append(msg)
                else:
                    errors.append(msg)
            if (ur - ul) / vw < 0.10 and (ub - ut) / vh < 0.10:
                warnings.append(f"subject_tiny_in_frame:{(ur-ul)/vw:.2f}x{(ub-ut)/vh:.2f}")

    return {"file": path, "type": "pipe", "passed": not errors, "errors": errors, "warnings": warnings, "metrics": metrics}


def _check_glb(path: str, opts) -> dict:
    errors, warnings = [], []
    size_mb = round(os.path.getsize(path) / (1024 * 1024), 3)
    gltf = _read_glb_json(path)
    mats = gltf.get("materials", [])
    missing_color = []
    default_white = []
    transmission_opaque = []

    for idx, m in enumerate(mats):
        name = m.get("name", f"mat_{idx}")
        pbr = m.get("pbrMetallicRoughness", {})
        has_tex = "baseColorTexture" in pbr
        has_fac = "baseColorFactor" in pbr
        exts = m.get("extensions", {})
        has_unlit = "KHR_materials_unlit" in exts and (has_tex or has_fac)
        if not has_tex and not has_fac and not has_unlit:
            missing_color.append(name)
        elif has_fac and not has_tex:
            fac = pbr["baseColorFactor"]
            met = pbr.get("metallicFactor", 1.0)
            nl = name.lower()
            if (
                len(fac) >= 3
                and all(abs(c - 1.0) < 1e-4 for c in fac[:3])
                and met == 0.0
                and not any(w in nl for w in WHITE_HINT_WORDS)
            ):
                default_white.append(name)
        if "KHR_materials_transmission" in exts and m.get("alphaMode", "OPAQUE") != "BLEND":
            transmission_opaque.append(name)

    if missing_color:
        errors.append(f"missing_base_color:{','.join(missing_color)}")
    if default_white:
        warnings.append(f"default_white_material:{','.join(default_white)}")
    if transmission_opaque:
        warnings.append(f"transmission_without_blend_alpha:{','.join(transmission_opaque)}")

    bmin, bmax, tris = _glb_bounds_and_tris(gltf)
    if tris == 0:
        errors.append("zero_triangles")
    if opts.max_tris and tris > opts.max_tris:
        errors.append(f"max_tris_exceeded:{tris}>{opts.max_tris}")

    metrics = {
        "size_mb": size_mb,
        "meshes": len(gltf.get("meshes", [])),
        "nodes": len(gltf.get("nodes", [])),
        "materials": len(mats),
        "images": len(gltf.get("images", [])),
        "animations": len(gltf.get("animations", [])),
        "tris": tris,
    }
    if bmin and bmax:
        metrics["dims"] = [round(bmax[k] - bmin[k], 5) for k in range(3)]
    return {"file": path, "type": "glb", "passed": not errors, "errors": errors, "warnings": warnings, "metrics": metrics}


def _check_3mf(path: str, opts) -> dict:
    errors, warnings = [], []
    unit, n_obj, n_verts, n_tris, bmin, bmax = _parse_3mf(path)
    if unit.lower() != "millimeter":
        errors.append(f"invalid_3mf_unit:{unit}")
    cap = opts.max_tris if opts.max_tris else 100000
    if n_tris <= 0:
        errors.append("zero_triangles")
    elif n_tris > cap:
        errors.append(f"max_tris_exceeded:{n_tris}>{cap}")

    metrics = {"unit": unit, "objects": n_obj, "verts": n_verts, "tris": n_tris, "size_kb": round(os.path.getsize(path) / 1024, 2)}
    if bmin and bmax:
        dims = [round(bmax[k] - bmin[k], 3) for k in range(3)]
        metrics["dims_mm"] = dims
        if max(dims) < 2.0:
            errors.append(f"suspiciously_small_unit_scale_error:max_dim={max(dims)}mm")
        elif max(dims) < 5.0:
            warnings.append(f"small_part_check_units:max_dim={max(dims)}mm")
        if min(dims) <= 0.0:
            errors.append(f"degenerate_zero_extent:dims={dims}")
    return {"file": path, "type": "3mf", "passed": not errors, "errors": errors, "warnings": warnings, "metrics": metrics}


def _check_stl(path: str, opts) -> dict:
    errors, warnings = [], []
    fmt, n_tris, bmin, bmax, tris_v = _parse_stl_tris(path, collect_tris=True, max_collect=250000)
    if n_tris <= 0:
        errors.append("zero_triangles")
    if opts.max_tris and n_tris > opts.max_tris:
        errors.append(f"max_tris_exceeded:{n_tris}>{opts.max_tris}")
    metrics = {"format": fmt, "tris": n_tris, "size_kb": round(os.path.getsize(path) / 1024, 2)}
    if bmin and bmax:
        metrics["dims"] = [round(bmax[k] - bmin[k], 4) for k in range(3)]
    if tris_v is not None:
        topo = _analyze_stl_topology(tris_v)
        metrics.update(topo)
        if getattr(opts, "require_watertight", False) and not topo["watertight"]:
            errors.append(
                f"non_watertight_stl:boundary={topo['boundary_edges']},non_manifold={topo['non_manifold_edges']}"
            )
        if topo["degenerate_tris"] > 0:
            warnings.append(f"degenerate_triangles:{topo['degenerate_tris']}")
    return {"file": path, "type": "stl", "passed": not errors, "errors": errors, "warnings": warnings, "metrics": metrics}


def _check_obj(path: str, opts) -> dict:
    errors, warnings = [], []
    fsize = os.path.getsize(path)
    n_verts, n_tris, bmin, bmax = _parse_obj(path)
    if n_tris <= 0:
        errors.append("zero_triangles")
    if opts.max_tris and n_tris > opts.max_tris:
        errors.append(f"max_tris_exceeded:{n_tris}>{opts.max_tris}")
    if fsize > SCULTA_OBJ_MAX_BYTES:
        warnings.append(f"exceeds_16mib_cap:{round(fsize/(1024*1024),2)}MiB")
    metrics = {"verts": n_verts, "tris": n_tris, "size_mb": round(fsize / (1024 * 1024), 3)}
    if bmin and bmax:
        metrics["dims"] = [round(bmax[k] - bmin[k], 4) for k in range(3)]
    return {"file": path, "type": "obj", "passed": not errors, "errors": errors, "warnings": warnings, "metrics": metrics}


def _check_fbx(path: str) -> dict:
    errors, warnings = [], []
    fsize = os.path.getsize(path)
    with open(path, "rb") as f:
        head = f.read(256)
    is_bin = head.startswith(b"Kaydara FBX Binary")
    is_ascii = b"; FBX" in head
    if not (is_bin or is_ascii):
        errors.append("invalid_fbx_header")
    if fsize <= 1024:
        errors.append(f"fbx_too_small:{fsize}B")
    return {"file": path, "type": "fbx", "passed": not errors, "errors": errors, "warnings": warnings, "metrics": {"format": "binary" if is_bin else ("ascii" if is_ascii else "unknown"), "size_mb": round(fsize / (1024 * 1024), 3)}}


def _check_mp4(path: str) -> dict:
    errors, warnings = [], []
    fsize = os.path.getsize(path)
    has_ftyp = False
    has_moov = False
    moov_ok = False
    with open(path, "rb") as f:
        pos = 0
        for _ in range(1024):
            if pos + 8 > fsize:
                break
            f.seek(pos)
            hdr = f.read(8)
            if len(hdr) < 8:
                break
            sz, btype = struct.unpack(">I4s", hdr)
            if sz == 1:
                ext = f.read(8)
                if len(ext) < 8:
                    break
                sz = struct.unpack(">Q", ext)[0]
                hdr_len = 16
            elif sz == 0:
                sz = fsize - pos
                hdr_len = 8
            else:
                hdr_len = 8
            if sz < hdr_len or pos + sz > fsize:
                break
            if btype == b"ftyp":
                has_ftyp = True
            elif btype == b"moov":
                has_moov = True
                moov_ok = (sz > hdr_len)
            pos += sz
    if not has_ftyp:
        errors.append("invalid_mp4_missing_ftyp")
    if not (has_moov and moov_ok):
        errors.append("invalid_mp4_missing_or_truncated_moov")
    if fsize <= 5120:
        errors.append(f"mp4_too_small:{fsize}B")
    return {"file": path, "type": "mp4", "passed": not errors, "errors": errors, "warnings": warnings, "metrics": {"size_mb": round(fsize / (1024 * 1024), 3), "has_moov": bool(has_moov and moov_ok)}}


def _check_gif(path: str) -> dict:
    errors, warnings = [], []
    fsize = os.path.getsize(path)
    with open(path, "rb") as f:
        data = f.read()
    head = data[:6]
    if head not in (b"GIF87a", b"GIF89a"):
        errors.append("invalid_gif_header")
    if fsize <= 2048:
        errors.append(f"gif_too_small:{fsize}B")

    frames = 0
    has_trailer = False
    if head in (b"GIF87a", b"GIF89a") and len(data) >= 13:
        packed = data[10]
        pos = 13
        if packed & 0x80:
            pos += 3 * (1 << ((packed & 0x07) + 1))
        n = len(data)
        while pos < n:
            b = data[pos]
            pos += 1
            if b == 0x3B:
                has_trailer = True
                break
            elif b == 0x21:  # Extension block
                if pos >= n:
                    break
                pos += 1  # extension label
                while pos < n:
                    sz = data[pos]
                    pos += 1
                    if sz == 0:
                        break
                    pos += sz
            elif b == 0x2C:  # Image descriptor
                if pos + 9 > n:
                    break
                ipacked = data[pos + 8]
                pos += 9
                if ipacked & 0x80:
                    pos += 3 * (1 << ((ipacked & 0x07) + 1))
                if pos >= n:
                    break
                pos += 1  # LZW minimum code size
                while pos < n:
                    sz = data[pos]
                    pos += 1
                    if sz == 0:
                        break
                    pos += sz
                if pos <= n:
                    frames += 1
            else:
                break

    if frames < 1:
        errors.append("gif_no_image_frames")
    if not has_trailer:
        errors.append("gif_missing_trailer")
    return {"file": path, "type": "gif", "passed": not errors, "errors": errors, "warnings": warnings, "metrics": {"size_kb": round(fsize / 1024, 2), "frames": frames}}


def _parse_svg_dim(val: str):
    if not val:
        return None
    m = re.match(r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(?:px|mm|cm|in|pt|pc|em|rem|%)?\s*$", val)
    if not m:
        return None
    return float(m.group(1))


def _check_svg(path: str) -> dict:
    errors, warnings = [], []
    fsize = os.path.getsize(path)
    root = ET.parse(path).getroot()
    root_tag = root.tag.split("}")[-1].lower()
    if root_tag != "svg":
        errors.append(f"invalid_svg_root:{root_tag}")

    vb = root.attrib.get("viewBox") or root.attrib.get("viewbox")
    vb_ok = False
    vb_dims = None
    if vb:
        parts = re.split(r"[\s,]+", vb.strip())
        if len(parts) == 4:
            try:
                _, _, vw, vh = [float(x) for x in parts]
                if vw > 0.0 and vh > 0.0:
                    vb_ok = True
                    vb_dims = [round(vw, 4), round(vh, 4)]
            except ValueError:
                pass
    w_val = _parse_svg_dim(root.attrib.get("width", ""))
    h_val = _parse_svg_dim(root.attrib.get("height", ""))
    wh_ok = (w_val is not None and h_val is not None and w_val > 0.0 and h_val > 0.0)
    if not (vb_ok or wh_ok):
        errors.append("svg_missing_or_nonpositive_dimensions")

    geom_tags = {"path", "line", "circle", "rect", "polygon", "polyline", "ellipse", "text"}
    elem_count = 0
    for el in root.iter():
        tag = el.tag.split("}")[-1].lower()
        if tag in geom_tags:
            if tag == "path" and not (el.attrib.get("d") or "").strip():
                continue
            elem_count += 1
    if elem_count == 0:
        errors.append("svg_no_geometry_elements")

    metrics = {"size_kb": round(fsize / 1024, 2), "elements": elem_count}
    if vb_dims:
        metrics["viewBox_dims"] = vb_dims
    elif wh_ok:
        metrics["dims"] = [w_val, h_val]
    return {"file": path, "type": "svg", "passed": not errors, "errors": errors, "warnings": warnings, "metrics": metrics}


def _check_dxf(path: str) -> dict:
    errors, warnings = [], []
    fsize = os.path.getsize(path)
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = [ln.rstrip("\r\n") for ln in f]

    has_section = False
    has_entities = False
    has_eof = False
    in_entities = False
    entity_count = 0
    entity_types = {"LINE", "LWPOLYLINE", "CIRCLE", "ARC", "POLYLINE", "SPLINE", "INSERT", "ELLIPSE", "MTEXT", "TEXT", "POINT", "SOLID", "3DFACE"}

    i = 0
    n = len(lines)
    while i + 1 < n:
        code = lines[i].strip()
        val = lines[i + 1].strip()
        vu = val.upper()
        i += 2
        if code == "0" and vu == "SECTION":
            has_section = True
        elif code == "2" and vu == "ENTITIES":
            has_entities = True
            in_entities = True
        elif code == "0" and vu == "ENDSEC":
            in_entities = False
        elif code == "0" and vu == "EOF":
            has_eof = True
        elif in_entities and code == "0" and vu in entity_types:
            entity_count += 1

    if not has_section:
        errors.append("dxf_missing_section")
    if not has_entities:
        errors.append("dxf_missing_entities_section")
    if not has_eof:
        errors.append("dxf_missing_eof")
    if entity_count == 0:
        errors.append("dxf_empty_entities")

    return {"file": path, "type": "dxf", "passed": not errors, "errors": errors, "warnings": warnings, "metrics": {"size_kb": round(fsize / 1024, 2), "entities": entity_count}}


def _check_pdf(path: str) -> dict:
    errors, warnings = [], []
    fsize = os.path.getsize(path)
    if fsize < 200:
        errors.append(f"pdf_too_small:{fsize}B")
    with open(path, "rb") as f:
        head = f.read(1024)
        if fsize > 1024:
            f.seek(max(0, fsize - 1024))
            tail = f.read(1024)
        else:
            tail = head
    if b"%PDF-" not in head:
        errors.append("invalid_pdf_header")
    if b"%%EOF" not in tail:
        errors.append("invalid_pdf_missing_eof")
    return {"file": path, "type": "pdf", "passed": not errors, "errors": errors, "warnings": warnings, "metrics": {"size_kb": round(fsize / 1024, 2)}}


def _check_png(path: str) -> dict:
    errors, warnings = [], []
    img = read_png(path)
    h, w, _ = img.shape
    luma = 0.299 * img[:, :, 0].astype(np.float32) + 0.587 * img[:, :, 1].astype(np.float32) + 0.114 * img[:, :, 2].astype(np.float32)
    mean_l = float(luma.mean())
    std_l = float(luma.std())
    pct_black = float((luma < 5.0).mean() * 100.0)
    pct_white = float((luma > 250.0).mean() * 100.0)
    if mean_l < 3.0:
        errors.append(f"all_black:mean_luma={mean_l:.2f}")
    elif mean_l > 252.0:
        errors.append(f"all_white:mean_luma={mean_l:.2f}")
    if std_l < 2.0:
        errors.append(f"flat_blank:std_luma={std_l:.2f}")
    if pct_white > 85.0:
        warnings.append(f"high_clipped_white:{pct_white:.1f}%")
    if pct_black > 90.0:
        warnings.append(f"mostly_near_black:{pct_black:.1f}%")
    metrics = {
        "res": f"{w}x{h}",
        "mean_luma": round(mean_l, 2),
        "std_luma": round(std_l, 2),
        "pct_near_black": round(pct_black, 1),
        "pct_near_white": round(pct_white, 1),
    }
    return {"file": path, "type": "png", "passed": not errors, "errors": errors, "warnings": warnings, "metrics": metrics}


def check_paths(
    paths: list[str],
    *,
    max_tris: int = 0,
    min_vis_px: int = 1,
    allow_edge_crop: bool = False,
    require_grounded: bool = False,
    ignore_parts: str = "",
    require_watertight: bool = False,
) -> dict:
    t0 = time.perf_counter()
    opts = SimpleNamespace(
        max_tris=int(max_tris),
        min_vis_px=int(min_vis_px),
        allow_edge_crop=bool(allow_edge_crop),
        require_grounded=bool(require_grounded),
        ignore_parts=str(ignore_parts or ""),
        require_watertight=bool(require_watertight),
    )
    targets = []
    for p in paths:
        if os.path.isdir(p):
            for entry in sorted(os.listdir(p)):
                fp = os.path.join(p, entry)
                if os.path.isfile(fp) and os.path.splitext(entry)[1].lower() in SUPPORTED_EXTS:
                    targets.append(fp)
        else:
            targets.append(p)

    results = []
    for fp in targets:
        if not os.path.exists(fp):
            results.append({"file": fp, "type": "missing", "passed": False, "errors": ["file_not_found"], "warnings": [], "metrics": {}})
            continue
        ext = os.path.splitext(fp)[1].lower()
        try:
            if ext == ".pipe":
                r = _check_pipe(fp, opts)
            elif ext == ".glb":
                r = _check_glb(fp, opts)
            elif ext == ".3mf":
                r = _check_3mf(fp, opts)
            elif ext == ".stl":
                r = _check_stl(fp, opts)
            elif ext == ".obj":
                r = _check_obj(fp, opts)
            elif ext == ".fbx":
                r = _check_fbx(fp)
            elif ext == ".mp4":
                r = _check_mp4(fp)
            elif ext == ".gif":
                r = _check_gif(fp)
            elif ext == ".png":
                r = _check_png(fp)
            elif ext == ".svg":
                r = _check_svg(fp)
            elif ext == ".dxf":
                r = _check_dxf(fp)
            elif ext == ".pdf":
                r = _check_pdf(fp)
            else:
                r = {"file": fp, "type": ext or "unknown", "passed": False, "errors": ["unsupported_extension"], "warnings": [], "metrics": {}}
        except Exception as exc:
            r = {"file": fp, "type": ext.lstrip(".") or "unknown", "passed": False, "errors": [f"exception:{exc}"], "warnings": [], "metrics": {}}
        results.append(r)

    passed_n = sum(1 for r in results if r["passed"])
    failed_n = len(results) - passed_n
    return {
        "overall_passed": failed_n == 0 and len(results) > 0,
        "passed_count": passed_n,
        "failed_count": failed_n,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "results": results,
    }


def cmd_check(opts) -> int:
    summary = check_paths(
        opts.paths,
        max_tris=opts.max_tris,
        min_vis_px=opts.min_vis_px,
        allow_edge_crop=opts.allow_edge_crop,
        require_grounded=opts.require_grounded,
        ignore_parts=opts.ignore_parts,
        require_watertight=getattr(opts, "require_watertight", False),
    )
    if opts.json_out:
        os.makedirs(os.path.dirname(os.path.abspath(opts.json_out)), exist_ok=True)
        with open(opts.json_out, "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["overall_passed"] else 1


# ---------------------------------------------------------------------------
# Subcommand: sheet
# ---------------------------------------------------------------------------

def cmd_sheet(opts) -> int:
    t0 = time.perf_counter()
    inputs = opts.inputs
    n = len(inputs)
    if n < 1 or n > 9:
        print(json.dumps({"error": f"sheet_supports_1_to_9_inputs,got_{n}"}))
        return 1

    if n == 1:
        cols, rows = 1, 1
    elif n == 2:
        cols, rows = 2, 1
    elif n <= 4:
        cols, rows = 2, 2
    elif n <= 6:
        cols, rows = 3, 2
    else:
        cols, rows = 3, 3

    total_w = int(opts.size)
    # Match cell aspect ratio to first input image (zero wasted black letterbox bars!)
    first_img = read_png(inputs[0])
    ih0, iw0 = first_img.shape[:2]
    cell_aspect = max(0.45, min(2.4, float(ih0) / max(1.0, float(iw0))))
    sep = 8
    cell_w = (total_w - sep * (cols + 1)) // cols
    cell_h = max(64, int(round(cell_w * cell_aspect)))
    out_w = cell_w * cols + sep * (cols + 1)
    out_h = cell_h * rows + sep * (rows + 1)

    canvas = np.empty((out_h, out_w, 3), dtype=np.uint8)
    canvas[:, :] = SEP_RGB

    labels = opts.labels or []
    for idx, ipath in enumerate(inputs):
        r = idx // cols
        c = idx % cols
        img = first_img if idx == 0 else read_png(ipath)
        cell = resize_rgb_letterbox(img, cell_w, cell_h, bg=BG_RGB)
        if idx < len(labels):
            lbl = labels[idx]
        else:
            stem = os.path.splitext(os.path.basename(ipath))[0]
            lbl = f"{idx + 1}:{stem}"
        scale = 2 if cell_w >= 360 else 1
        draw_label(cell, 8, 8, lbl, scale=scale)
        oy = sep + r * (cell_h + sep)
        ox = sep + c * (cell_w + sep)
        canvas[oy:oy + cell_h, ox:ox + cell_w] = cell

    write_png(opts.out, canvas)
    info = {
        "out": os.path.abspath(opts.out),
        "width": out_w,
        "height": out_h,
        "grid": f"{cols}x{rows}",
        "bytes": os.path.getsize(opts.out),
        "inputs": len(inputs),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }
    print(json.dumps(info, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------------------
# Subcommand: contract
# ---------------------------------------------------------------------------

def _module_bounds_tris(path: str):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".obj":
        _, tris, bmin, bmax = _parse_obj(path)
        return bmin, bmax, tris
    if ext == ".stl":
        _, tris, bmin, bmax = _parse_stl(path)
        return bmin, bmax, tris
    if ext == ".3mf":
        _, _, _, tris, bmin, bmax = _parse_3mf(path)
        return bmin, bmax, tris
    if ext == ".glb":
        return _glb_bounds_and_tris(_read_glb_json(path))
    if ext == ".pipe":
        data = _run_bob_eval(path, visibility=False)
        if not data.get("ok"):
            raise RuntimeError(f"bob_eval_failed:{data.get('error')}")
        parts = data.get("parts", {})
        bmin = [math.inf, math.inf, math.inf]
        bmax = [-math.inf, -math.inf, -math.inf]
        tris = 0
        for info in parts.values():
            tris += int(info.get("faces", 0))
            lo, hi = info.get("bbox_min"), info.get("bbox_max")
            if lo and hi:
                for k in range(3):
                    if lo[k] < bmin[k]: bmin[k] = lo[k]
                    if hi[k] > bmax[k]: bmax[k] = hi[k]
        if not all(math.isfinite(x) for x in bmin):
            return None, None, tris
        return bmin, bmax, tris
    raise ValueError(f"unsupported_module_ext:{ext}")


def cmd_contract(opts) -> int:
    t0 = time.perf_counter()
    spec_path = os.path.abspath(opts.spec)
    with open(spec_path, "r", encoding="utf-8") as f:
        spec = json.load(f)
    base_dir = os.path.abspath(opts.base_dir) if opts.base_dir else os.path.dirname(spec_path)

    mod_results = []
    mod_bboxes = {}
    failed_modules = set()

    for m in spec.get("modules", []):
        mid = m["id"]
        fp = m["file"] if os.path.isabs(m["file"]) else os.path.join(base_dir, m["file"])
        errors = []
        tol = float(m.get("tol", 0.005))
        max_tris = m.get("max_tris")
        bmin, bmax, tris = None, None, 0

        if not os.path.exists(fp):
            errors.append("file_not_found")
        elif os.path.getsize(fp) == 0:
            errors.append("empty_file")
        else:
            try:
                bmin, bmax, tris = _module_bounds_tris(fp)
                if bmin is None or bmax is None:
                    errors.append("missing_bounds")
                else:
                    mod_bboxes[mid] = (bmin, bmax)
                    env_min = m.get("envelope_min")
                    env_max = m.get("envelope_max")
                    if env_min and len(env_min) == 3:
                        for k, ax in enumerate("xyz"):
                            if bmin[k] < env_min[k] - tol:
                                errors.append(f"envelope_min_{ax}:{bmin[k]:.5f}<{env_min[k] - tol:.5f}")
                    if env_max and len(env_max) == 3:
                        for k, ax in enumerate("xyz"):
                            if bmax[k] > env_max[k] + tol:
                                errors.append(f"envelope_max_{ax}:{bmax[k]:.5f}>{env_max[k] + tol:.5f}")
                if max_tris and tris > max_tris:
                    errors.append(f"max_tris_exceeded:{tris}>{max_tris}")
            except Exception as exc:
                errors.append(f"exception:{exc}")

        if errors:
            failed_modules.add(mid)
        mod_results.append({
            "id": mid,
            "file": fp,
            "passed": not errors,
            "tris": tris,
            "bbox_min": [round(x, 5) for x in bmin] if bmin else None,
            "bbox_max": [round(x, 5) for x in bmax] if bmax else None,
            "errors": errors,
        })

    seam_results = []
    axis_map = {"x": 0, "y": 1, "z": 2}
    for s in spec.get("seams", []):
        a_id, b_id = s["a"], s["b"]
        ax_name = s.get("axis", "z").lower()
        ax = axis_map.get(ax_name, 2)
        mode = s.get("mode", "touch").lower()
        exp_gap = float(s.get("expected_gap", 0.0))
        tol = float(s.get("tol", 0.002))
        errors = []
        measured = None

        if a_id not in mod_bboxes or b_id not in mod_bboxes:
            errors.append("missing_module_bounds")
        else:
            a_min, a_max = mod_bboxes[a_id]
            b_min, b_max = mod_bboxes[b_id]
            if mode == "touch":
                gap = b_min[ax] - a_max[ax]
                measured = round(gap, 5)
                if abs(gap - exp_gap) > tol:
                    errors.append(f"touch_gap_{ax_name}:{gap:.5f}_vs_expected_{exp_gap:.5f}_tol_{tol:.5f}")
            elif mode == "clearance":
                gap = b_min[ax] - a_max[ax]
                measured = round(gap, 5)
                if gap < exp_gap - tol:
                    errors.append(f"clearance_{ax_name}:{gap:.5f}<min_{exp_gap - tol:.5f}")
            elif mode == "overlap":
                overlaps = [min(a_max[k], b_max[k]) - max(a_min[k], b_min[k]) for k in range(3)]
                min_ov = min(overlaps)
                measured = round(min_ov, 5)
                if min_ov < exp_gap - tol:
                    errors.append(f"overlap_insufficient:min={min_ov:.5f}<expected_{exp_gap - tol:.5f}")
            else:
                errors.append(f"unknown_seam_mode:{mode}")

        if errors:
            failed_modules.add(b_id)
        seam_results.append({
            "a": a_id,
            "b": b_id,
            "axis": ax_name,
            "mode": mode,
            "expected_gap": exp_gap,
            "measured": measured,
            "tol": tol,
            "passed": not errors,
            "errors": errors,
        })

    overall = (len(failed_modules) == 0) and all(s["passed"] for s in seam_results)
    report = {
        "name": spec.get("name", os.path.basename(spec_path)),
        "units": spec.get("units", "m"),
        "overall_passed": overall,
        "failed_modules": sorted(failed_modules),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "modules": mod_results,
        "seams": seam_results,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if overall else 1


def _file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def cmd_cache(opts) -> int:
    t0 = time.perf_counter()
    spec_path = os.path.abspath(opts.spec)
    with open(spec_path, "r", encoding="utf-8") as f:
        spec = json.load(f)
    base_dir = os.path.abspath(opts.base_dir) if opts.base_dir else os.path.dirname(spec_path)
    manifest_path = os.path.abspath(opts.manifest) if opts.manifest else os.path.join(base_dir, ".build_cache.json")
    old_map = {}
    if os.path.exists(manifest_path):
        try:
            old_map = json.load(open(manifest_path, encoding="utf-8"))
        except Exception:
            old_map = {}

    new_map = {}
    dirty, clean, missing = [], [], []
    for m in spec.get("modules", []):
        mid = m["id"]
        src_rel = m.get("source") or m["file"]
        src_fp = src_rel if os.path.isabs(src_rel) else os.path.join(base_dir, src_rel)
        out_fp = m["file"] if os.path.isabs(m["file"]) else os.path.join(base_dir, m["file"])
        if not os.path.exists(src_fp) or not os.path.exists(out_fp):
            missing.append(mid)
            dirty.append(mid)
            continue
        meta = json.dumps({
            "envelope_min": m.get("envelope_min"),
            "envelope_max": m.get("envelope_max"),
            "tol": m.get("tol"),
            "max_tris": m.get("max_tris"),
        }, sort_keys=True)
        digest = hashlib.sha256((_file_sha256(src_fp) + "|" + _file_sha256(out_fp) + "|" + meta).encode("utf-8")).hexdigest()
        new_map[mid] = digest
        if old_map.get(mid) == digest:
            clean.append(mid)
        else:
            dirty.append(mid)

    if opts.update:
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(new_map, f, ensure_ascii=False, indent=2)

    out = {
        "manifest": manifest_path,
        "updated": bool(opts.update),
        "dirty_modules": dirty,
        "clean_modules": clean,
        "missing_modules": missing,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_params(opts) -> int:
    """Single-source params.json dependency impact analyzer (transitive over seams)."""
    t0 = time.perf_counter()
    spec_path = os.path.abspath(opts.spec)
    params_path = os.path.abspath(opts.params)
    with open(spec_path, "r", encoding="utf-8") as f:
        spec = json.load(f)
    with open(params_path, "r", encoding="utf-8") as f:
        cur_params = json.load(f)
    base_dir = os.path.abspath(opts.base_dir) if opts.base_dir else os.path.dirname(spec_path)
    manifest_path = os.path.abspath(opts.manifest) if opts.manifest else os.path.join(base_dir, ".params_cache.json")
    old_params = {}
    if os.path.exists(manifest_path):
        try:
            old_params = json.load(open(manifest_path, encoding="utf-8"))
        except Exception:
            old_params = {}

    all_keys = sorted(set(cur_params.keys()) | set(old_params.keys()))
    changed = [k for k in all_keys if cur_params.get(k) != old_params.get(k)]
    changed_set = set(changed)

    impacted = set()
    all_mods = [m["id"] for m in spec.get("modules", [])]
    for m in spec.get("modules", []):
        uses = set(m.get("uses_params", []))
        if uses & changed_set:
            impacted.add(m["id"])

    # Propagate transitively along seams (a -> b and b -> a when shared seam exists)
    adj = {mid: set() for mid in all_mods}
    for s in spec.get("seams", []):
        a, b = s.get("a"), s.get("b")
        if a in adj and b in adj:
            adj[a].add(b)
            adj[b].add(a)
    queue = list(impacted)
    seen = set(impacted)
    while queue:
        u = queue.pop(0)
        for v in adj.get(u, ()):
            if v not in seen:
                seen.add(v)
                queue.append(v)
    transitive_only = sorted(seen - impacted)
    unchanged = sorted(set(all_mods) - seen)

    if opts.update:
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(cur_params, f, ensure_ascii=False, indent=2)

    out = {
        "params_file": params_path,
        "manifest": manifest_path,
        "updated": bool(opts.update),
        "changed_params": changed,
        "direct_impacted_modules": sorted(impacted),
        "seam_neighbor_modules": transitive_only,
        "impacted_modules": sorted(seen),
        "unchanged_modules": unchanged,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# CLI Entry
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description="Zero-Token 3D QA Gate, Contact Sheet Stitcher & Contract Verifier")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_chk = sub.add_parser("check", help="Validate 3D models, scripts, renders, and videos")
    p_chk.add_argument("paths", nargs="+", help="Files or directories to check")
    p_chk.add_argument("--max-tris", type=int, default=0, help="Triangle budget limit")
    p_chk.add_argument("--min-vis-px", type=int, default=1, help="Minimum visible pixels per non-ignored .pipe part")
    p_chk.add_argument("--allow-edge-crop", action="store_true", help="Downgrade frame-edge crop from error to warning")
    p_chk.add_argument("--require-grounded", action="store_true", help="Fail .pipe if min_z deviates from 0 by > 0.01")
    p_chk.add_argument("--ignore-parts", default="", help="Comma-separated part names to skip in visibility/crop checks")
    p_chk.add_argument("--require-watertight", action="store_true", help="Fail .stl if boundary or non-manifold edges > 0")
    p_chk.add_argument("--json-out", default="", help="Optional path to save JSON report")

    p_sh = sub.add_parser("sheet", help="Stitch 1-9 PNG renders into a labeled contact sheet")
    p_sh.add_argument("--inputs", nargs="+", required=True, help="1-9 input PNG paths")
    p_sh.add_argument("--out", required=True, help="Output contact sheet PNG path")
    p_sh.add_argument("--size", type=int, default=1024, help="Target sheet width (height scales with grid)")
    p_sh.add_argument("--labels", nargs="*", default=None, help="Optional labels per image")

    p_ct = sub.add_parser("contract", help="Verify modular assembly contract JSON")
    p_ct.add_argument("--spec", required=True, help="Path to assembly_contract.json")
    p_ct.add_argument("--base-dir", default="", help="Base directory for relative module paths")

    p_ca = sub.add_parser("cache", help="Detect dirty/clean modules via SHA-256 build cache")
    p_ca.add_argument("--spec", required=True, help="Path to assembly_contract.json")
    p_ca.add_argument("--base-dir", default="", help="Base directory for relative module paths")
    p_ca.add_argument("--manifest", default="", help="Cache manifest path (default: <base-dir>/.build_cache.json)")
    p_ca.add_argument("--update", action="store_true", help="Write updated SHA-256 manifest after passing build")

    p_pm = sub.add_parser("params", help="Track changed params.json keys & impacted assembly modules")
    p_pm.add_argument("--spec", required=True, help="Path to assembly_contract.json")
    p_pm.add_argument("--params", required=True, help="Path to params.json")
    p_pm.add_argument("--base-dir", default="", help="Base directory for cache manifest")
    p_pm.add_argument("--manifest", default="", help="Params snapshot path (default: <base-dir>/.params_cache.json)")
    p_pm.add_argument("--update", action="store_true", help="Save current params.json snapshot")

    args = parser.parse_args()
    if args.cmd == "check":
        return cmd_check(args)
    if args.cmd == "sheet":
        return cmd_sheet(args)
    if args.cmd == "contract":
        return cmd_contract(args)
    if args.cmd == "cache":
        return cmd_cache(args)
    if args.cmd == "params":
        return cmd_params(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
