#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Zero-dependency local PBR GLB live preview server (PC + real LAN IP phone view).

Serves glb_live_preview.html (offline WebGL2 PBR renderer with normal/ORM/clearcoat/
sheen/transmission + procedural HDR studio strip-light reflections), the target .glb,
and optional Cycles reference PNGs for 1-click ground-truth comparison.

Filters out virtual/proxy/TUN interfaces (198.18.0.0/15, 169.254.0.0/16, 100.64.0.0/10,
127.0.0.0/8) so mobile LAN URLs actually work on Wi-Fi!
"""
from __future__ import annotations

import argparse
import base64
import http.server
import ipaddress
import json
import mimetypes
import os
import secrets
import socket
import socketserver
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

HTML_FILE = Path(__file__).resolve().parent / "glb_live_preview.html"
INLINE_SLOT = "<!--__INLINE_MODEL_SLOT__-->"
VALID_PRESETS = ("luxury_dark", "museum_gallery", "apple_minimal")


def _parse_ref_specs(ref_items: list[str] | None) -> list[dict[str, str]]:
    refs: list[dict[str, str]] = []
    for item in (ref_items or []):
        if isinstance(item, dict):
            rp = str(item.get("path") or "")
            lbl = str(item.get("label") or Path(rp).stem)
        elif "=" in item and not Path(item).exists():
            lbl, rp = item.split("=", 1)
        else:
            rp = str(item)
            lbl = Path(rp).stem
        if not rp:
            continue
        p_obj = Path(rp).resolve()
        if p_obj.is_file():
            refs.append({"label": lbl.strip() or p_obj.stem, "path": str(p_obj)})
    return refs


def bundle_standalone_html(
    glb_path: str | Path,
    out_html: str | Path,
    title: str = "",
    preset: str = "luxury_dark",
    refs: list[str] | list[dict[str, str]] | None = None,
    embed_refs: bool = True,
) -> dict[str, Any]:
    """Pack GLB (and optional reference PNGs) into a single double-clickable offline HTML file."""
    glb_p = Path(glb_path).resolve()
    if not glb_p.is_file():
        raise FileNotFoundError(f"glb_not_found: {glb_p}")
    out_p = Path(out_html).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    template = HTML_FILE.read_text(encoding="utf-8")
    if INLINE_SLOT not in template:
        raise ValueError(f"Missing inline slot marker {INLINE_SLOT!r} in {HTML_FILE}")

    glb_bytes = glb_p.read_bytes()
    embedded_refs: list[dict[str, str]] = []
    if embed_refs and refs:
        for r in _parse_ref_specs(refs):
            rp = Path(r["path"])
            ctype = mimetypes.guess_type(str(rp))[0] or "image/png"
            b64_img = base64.b64encode(rp.read_bytes()).decode("ascii")
            embedded_refs.append({"label": r["label"], "url": f"data:{ctype};base64,{b64_img}"})

    safe_preset = preset if preset in VALID_PRESETS else "luxury_dark"
    payload = {
        "title": title or glb_p.stem,
        "preset": safe_preset,
        "bytes": len(glb_bytes),
        "glb_b64": base64.b64encode(glb_bytes).decode("ascii"),
        "refs": embedded_refs,
    }
    payload_js = (
        json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    inject = f"<script>window.__INLINE_MODEL__={payload_js};</script>"
    html_out = template.replace(INLINE_SLOT, inject, 1)
    out_p.write_text(html_out, encoding="utf-8", newline="\n")
    return {
        "ok": True,
        "engine": "glb_webgl2_pbr_singlefile",
        "html": str(out_p),
        "glb": str(glb_p),
        "bytes": out_p.stat().st_size,
        "glb_bytes": len(glb_bytes),
        "refs": len(embedded_refs),
    }


def _is_real_lan_ipv4(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if ip.version != 4 or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        return False
    # Reject Clash/proxy Fake-IP benchmark range 198.18.0.0/15 & CGNAT Tailscale 100.64.0.0/10
    if ip in ipaddress.ip_network("198.18.0.0/15"):
        return False
    if ip in ipaddress.ip_network("100.64.0.0/10"):
        return False
    return ip.is_private


def detect_lan_ip() -> str | None:
    """Best-effort real Wi-Fi/Ethernet RFC1918 IPv4 (never returns proxy 198.18.x.x)."""
    cands: list[str] = []
    # 1. Inspect local host addresses from getaddrinfo
    try:
        for res in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = res[4][0]
            if _is_real_lan_ipv4(ip) and ip not in cands:
                cands.append(ip)
    except OSError:
        pass
    # 2. UDP routing probe (no packets sent)
    for target in ("223.5.5.5", "8.8.8.8"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.connect((target, 80))
                ip = s.getsockname()[0]
                if _is_real_lan_ipv4(ip) and ip not in cands:
                    cands.insert(0, ip)
            finally:
                s.close()
        except OSError:
            continue
    # Prefer 192.168.* then 10.* then 172.16-31.*
    def _rank(s: str) -> int:
        if s.startswith("192.168."):
            return 0
        if s.startswith("10."):
            return 1
        return 2
    if not cands:
        return None
    cands.sort(key=_rank)
    return cands[0]


def _pick_port(host: str, preferred: int) -> int:
    for port in (preferred, *range(8430, 8480), 0):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((host, port))
            chosen = s.getsockname()[1]
            s.close()
            return chosen
        except OSError:
            continue
    raise RuntimeError("No free TCP port found")


class _ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _make_handler(state: dict[str, Any]):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _auth_ok(self, qs: dict[str, list[str]]) -> bool:
            tok = state["token"]
            if not tok:
                return True
            got = (qs.get("k") or [""])[0]
            return secrets.compare_digest(got, tok)

        def _send_bytes(self, code: int, body: bytes, ctype: str, cache: str = "no-store") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urlsplit(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)
            if not self._auth_ok(qs):
                self._send_bytes(403, b"forbidden", "text/plain; charset=utf-8")
                return

            if path in ("/", "/index.html"):
                raw = HTML_FILE.read_bytes()
                self._send_bytes(200, raw, "text/html; charset=utf-8")
                return

            if path == "/meta":
                glb_p: Path = state["glb_path"]
                st = glb_p.stat() if glb_p.exists() else None
                refs = [{"label": r["label"], "url": f"/ref/{i}?k={state['token']}"} for i, r in enumerate(state["refs"])]
                payload = {
                    "status": "ok" if st else "missing",
                    "title": state["title"],
                    "preset": state["preset"],
                    "glb_url": f"/model.glb?k={state['token']}&v={int(st.st_mtime_ns) if st else 0}",
                    "bytes": st.st_size if st else 0,
                    "mtime_ns": int(st.st_mtime_ns) if st else 0,
                    "refs": refs,
                }
                self._send_bytes(200, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return

            if path == "/model.glb":
                glb_p = state["glb_path"]
                if not glb_p.is_file():
                    self._send_bytes(404, b"glb_not_found", "text/plain; charset=utf-8")
                    return
                self._send_bytes(200, glb_p.read_bytes(), "model/gltf-binary")
                return

            if path.startswith("/ref/"):
                try:
                    idx = int(path.split("/")[2])
                    rp = Path(state["refs"][idx]["path"])
                except Exception:
                    self._send_bytes(404, b"not_found", "text/plain; charset=utf-8")
                    return
                if not rp.is_file():
                    self._send_bytes(404, b"missing", "text/plain; charset=utf-8")
                    return
                ctype = mimetypes.guess_type(str(rp))[0] or "image/png"
                self._send_bytes(200, rp.read_bytes(), ctype)
                return

            if path == "/health":
                self._send_bytes(200, b'{"ok":true}', "application/json")
                return

            self._send_bytes(404, b"not_found", "text/plain; charset=utf-8")

    return Handler


def main() -> int:
    ap = argparse.ArgumentParser(description="Serve local GLB or bundle standalone single-file WebGL2 PBR HTML viewer.")
    ap.add_argument("glb", help="Path to .glb file")
    ap.add_argument("--title", default="", help="Display title")
    ap.add_argument("--preset", default="luxury_dark", choices=list(VALID_PRESETS), help="Initial studio rig")
    ap.add_argument("--ref", action="append", default=[], help="Optional Cycles reference PNG: LABEL=PATH or PATH")
    ap.add_argument("--bundle", metavar="OUT_HTML", default="", help="Write standalone single-file offline HTML (no background server)")
    ap.add_argument("--no-refs", action="store_true", help="Skip embedding --ref images when bundling standalone HTML")
    ap.add_argument("--port", type=int, default=8430)
    ap.add_argument("--lan", action="store_true", help="Bind 0.0.0.0 and return real RFC1918 LAN IP URL")
    ap.add_argument("--no-open", action="store_true", help="Do not launch browser automatically")
    ap.add_argument("--json", action="store_true", help="Print single-line startup JSON")
    ap.add_argument("--no-token", action="store_true", help="Disable query token")
    args = ap.parse_args()

    glb_path = Path(args.glb).resolve()
    if not glb_path.is_file():
        msg = {"ok": False, "error": f"glb_not_found: {glb_path}"}
        print(json.dumps(msg, ensure_ascii=False), flush=True)
        return 1

    if args.bundle:
        info = bundle_standalone_html(
            glb_path,
            args.bundle,
            title=args.title,
            preset=args.preset,
            refs=args.ref,
            embed_refs=not args.no_refs,
        )
        if args.json:
            print(json.dumps(info, ensure_ascii=False), flush=True)
        else:
            mb = info["bytes"] / 1048576.0
            print(f"Standalone PBR HTML: {info['html']} ({mb:.2f} MB, refs={info['refs']})", flush=True)
        if not args.no_open:
            webbrowser.open(Path(info["html"]).as_uri())
        return 0

    refs = _parse_ref_specs(args.ref)

    token = "" if args.no_token else secrets.token_urlsafe(8)
    bind_host = "0.0.0.0" if args.lan else "127.0.0.1"
    port = _pick_port(bind_host, args.port)
    lan_ip = detect_lan_ip() if args.lan else None

    state = {
        "glb_path": glb_path,
        "title": args.title or glb_path.stem,
        "preset": args.preset,
        "refs": refs,
        "token": token,
    }
    srv = _ThreadingHTTPServer((bind_host, port), _make_handler(state))
    qs = f"?k={token}" if token else ""
    url = f"http://127.0.0.1:{port}/{qs}"
    lan_url = f"http://{lan_ip}:{port}/{qs}" if lan_ip else None

    info = {
        "ok": True,
        "engine": "glb_webgl2_pbr",
        "url": url,
        "lan": lan_url,
        "port": port,
        "glb": str(glb_path),
        "refs": len(refs),
    }
    if args.json:
        print(json.dumps(info, ensure_ascii=False), flush=True)
    else:
        print(f"GLB PBR Preview: {url}", flush=True)
        if lan_url:
            print(f"LAN / Mobile:    {lan_url}", flush=True)

    if not args.no_open:
        threading.Timer(0.25, lambda: webbrowser.open(url)).start()

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
