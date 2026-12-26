#!/usr/bin/env python3
"""Parallel public 3D asset search across verified free / CC0 / open APIs.

Queries live, no-API-key public endpoints concurrently and prints compact
results sorted by license/access preference:
  1. CC0 / Public Domain, no login required (direct download)
  2. Free open-source / community repositories (direct or free login)
  3. Free attribution / login-required models (CC-BY / CC-BY-SA)
  4. Non-commercial / restricted free downloads (clearly flagged)

Never searches paid-only store items or calls paid cloud generation APIs.
Also emits targeted bilingual web fallback queries for platforms without
open unauthenticated search APIs (GrabCAD, Fab Free, Thingiverse,
MakerWorld, Thangs, CGTrader Free, NASA 3D, NIH 3D, Quaternius, Kenney,
TraceParts, McMaster-Carr).

Usage:
  python search_public_assets.py "Porsche 911" --alt "992 coupe" --limit 8
  python search_public_assets.py "armchair" --type model --cc0-only
  python search_public_assets.py "walnut wood" --type material --format md
  python search_public_assets.py "triceratops" --type model --out hits.json
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

USER_AGENT = "modeling-3d-pipeline/5.1 (+public-asset-search)"
CACHE_TTL_SEC = 24 * 3600


def _http_json(
    url: str,
    *,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 8.0,
) -> Any:
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _dedupe_queries(primary: str, alts: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in [primary, *alts]:
        q = (raw or "").strip()
        if not q:
            continue
        key = q.lower()
        if key not in seen:
            seen.add(key)
            out.append(q)
    return out


def _tokens(query: str) -> list[str]:
    return [t for t in re.split(r"[\s_\-/.,]+", query.lower()) if len(t) >= 2]


def _classify_license(label: str) -> tuple[str, bool, bool]:
    """Return (normalized_label, is_cc0_or_pd, commercial_ok)."""
    raw = (label or "unknown").strip()
    low = raw.lower()
    if "cc0" in low or "public domain" in low:
        return raw, True, True
    if "noncommercial" in low or "-nc" in low or " nc" in low:
        return raw, False, False
    if "noderivatives" in low or "-nd" in low or " nd" in low:
        return raw, False, False
    if any(k in low for k in ("cc attribution", "cc-by", "cc by", "mit", "apache", "gpl", "bsd")):
        return raw, False, True
    return raw, False, True


def _rank_key(item: dict[str, Any]) -> tuple[int, int, int, str]:
    lic_tier = 0 if item.get("is_cc0") else (1 if item.get("commercial_ok") else 2)
    login_tier = 0 if not item.get("login_required") else 1
    match_tier = -int(item.get("score", 0))
    return (lic_tier, login_tier, match_tier, item.get("title", "").lower())


def _relevance_score(title: str, queries: list[str], extra: str = "") -> int:
    tl = (title or "").lower()
    hay = f"{tl} {(extra or '').lower()}"
    best = 0
    for q in queries:
        ql = q.lower().strip()
        toks = _tokens(q)
        if not ql or not toks:
            continue
        if ql in tl:
            best = max(best, 20 + len(toks))
        elif all(t in tl for t in toks):
            best = max(best, 14 + len(toks))
        elif ql in hay:
            best = max(best, 10 + len(toks))
        else:
            t_hits = sum(1 for t in toks if t in tl)
            h_hits = sum(1 for t in toks if t in hay)
            if t_hits > 0:
                best = max(best, 6 + t_hits)
            elif h_hits == len(toks):
                best = max(best, 4 + h_hits)
    return best


def _load_polyhaven_catalog(ph_type: str, timeout: float) -> dict[str, Any]:
    cache_path = Path(tempfile.gettempdir()) / f"modeling_ph_cache_{ph_type}.json"
    now = time.time()
    if cache_path.exists() and (now - cache_path.stat().st_mtime) < CACHE_TTL_SEC:
        try:
            return json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    data = _http_json(f"https://api.polyhaven.com/assets?t={ph_type}", timeout=timeout)
    try:
        cache_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return data


def search_polyhaven(queries: list[str], asset_type: str, limit: int, timeout: float) -> list[dict[str, Any]]:
    type_map = {
        "model": ["models"],
        "material": ["textures"],
        "hdri": ["hdris"],
        "all": ["models", "textures", "hdris"],
        "cad": [],
        "print": ["models"],
    }
    ph_types = type_map.get(asset_type, ["models"])
    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    for ph_type in ph_types:
        catalog = _load_polyhaven_catalog(ph_type, timeout)
        scored: list[tuple[int, str, dict[str, Any]]] = []
        for aid, meta in catalog.items():
            if not isinstance(meta, dict):
                continue
            hay = " ".join([
                aid,
                str(meta.get("name", "")),
                " ".join(str(x) for x in meta.get("categories", [])),
                " ".join(str(x) for x in meta.get("tags", [])),
            ]).lower()
            best = 0
            for q in queries:
                ql = q.lower()
                toks = _tokens(q)
                if not toks:
                    continue
                if ql in hay:
                    best = max(best, 10 + len(toks))
                else:
                    matched = sum(1 for t in toks if t in hay)
                    if matched == len(toks):
                        best = max(best, 6 + matched)
                    elif matched > 0 and len(toks) > 1:
                        best = max(best, matched)
            if best > 0 and aid not in seen:
                seen.add(aid)
                scored.append((best, aid, meta))
        scored.sort(key=lambda x: (-x[0], x[1]))
        kind_url = {"models": "a", "textures": "a", "hdris": "a"}[ph_type]
        for score, aid, meta in scored[:limit]:
            hits.append({
                "source": "polyhaven",
                "id": aid,
                "kind": ph_type[:-1] if ph_type.endswith("s") else ph_type,
                "title": str(meta.get("name") or aid),
                "license": "CC0 Public Domain",
                "is_cc0": True,
                "commercial_ok": True,
                "login_required": False,
                "paid": False,
                "face_count": meta.get("polycount"),
                "formats": ["gltf", "blend", "fbx"] if ph_type == "models" else (["hdr", "exr"] if ph_type == "hdris" else ["png", "jpg", "exr"]),
                "url": f"https://polyhaven.com/{kind_url}/{aid}",
                "score": score + 2,
                "note": "Direct CC0 via blender MCP import_asset(source='polyhaven') or web",
            })
    return hits[:limit]


def search_sketchfab(
    queries: list[str],
    limit: int,
    cc0_only: bool,
    timeout: float,
) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    passes = [("cc0", True)] if cc0_only else [("cc0", True), ("", False)]
    for q in queries:
        for lic_slug, is_cc0_pass in passes:
            params = {
                "type": "models",
                "downloadable": "true",
                "q": q,
                "count": str(max(1, min(limit, 24))),
                "sort_by": "-likeCount",
            }
            if lic_slug:
                params["licenses"] = lic_slug
            url = "https://api.sketchfab.com/v3/search?" + urllib.parse.urlencode(params)
            data = _http_json(url, timeout=timeout)
            for m in data.get("results") or []:
                uid = str(m.get("uid") or "")
                if not uid or uid in seen or not m.get("isDownloadable", True):
                    continue
                if m.get("isAgeRestricted"):
                    continue
                lic_obj = m.get("license") or {}
                lic_label, is_cc0, comm_ok = _classify_license(str(lic_obj.get("label") or ("CC0" if is_cc0_pass else "check_page")))
                if cc0_only and not is_cc0:
                    continue
                title = str(m.get("name") or uid)
                rel = _relevance_score(title, queries)
                if rel < 6:
                    # Drop weak tag/description-only hits (e.g. unrelated scans)
                    continue
                seen.add(uid)
                archives = sorted((m.get("archives") or {}).keys())
                hits.append({
                    "source": "sketchfab",
                    "id": uid,
                    "kind": "model",
                    "title": title,
                    "license": lic_label,
                    "is_cc0": is_cc0,
                    "commercial_ok": comm_ok,
                    "login_required": True,
                    "paid": False,
                    "face_count": m.get("faceCount"),
                    "animated": bool((m.get("animationCount") or 0) > 0),
                    "formats": archives or ["gltf", "glb", "source"],
                    "url": str(m.get("viewerUrl") or f"https://sketchfab.com/3d-models/{uid}"),
                    "score": rel + (2 if is_cc0 else 0),
                    "note": "Free downloadable; free Sketchfab login needed (or blender MCP import_asset if authenticated)",
                })
                if len(hits) >= limit * 2:
                    break
    hits.sort(key=_rank_key)
    return hits[:limit]


def search_printables(queries: list[str], limit: int, timeout: float) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    gql_url = "https://api.printables.com/graphql/"
    for q in queries:
        safe_q = json.dumps(q)
        body = json.dumps({
            "query": f"{{ searchPrints2(query: {safe_q}, limit: {max(1, min(limit, 12))}) {{ items {{ id name slug user {{ publicUsername }} }} }} }}"
        }).encode("utf-8")
        data = _http_json(gql_url, data=body, headers={"Content-Type": "application/json"}, timeout=timeout)
        items = (((data.get("data") or {}).get("searchPrints2") or {}).get("items")) or []
        for it in items:
            pid = str(it.get("id") or "")
            if not pid or pid in seen:
                continue
            seen.add(pid)
            slug = str(it.get("slug") or "")
            hits.append({
                "source": "printables",
                "id": pid,
                "kind": "print",
                "title": str(it.get("name") or pid),
                "license": "check_page (Printables free/CC)",
                "is_cc0": False,
                "commercial_ok": True,
                "login_required": False,
                "paid": False,
                "face_count": None,
                "formats": ["stl", "3mf", "step?"],
                "url": f"https://www.printables.com/model/{pid}-{slug}",
                "score": 6,
                "note": "Verify exact CC license badge on page before commercial use",
            })
            if len(hits) >= limit:
                return hits
    return hits


def search_ambientcg(queries: list[str], asset_type: str, limit: int, timeout: float) -> list[dict[str, Any]]:
    acg_types = {
        "material": ["Material"],
        "hdri": ["HDRI"],
        "all": ["Material", "HDRI"],
    }.get(asset_type, [])
    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    for t in acg_types:
        search_terms: list[str] = []
        for q in queries:
            if q not in search_terms:
                search_terms.append(q)
            for tok in _tokens(q):
                if tok not in ("the", "and", "for", "with", "3d", "model", "pbr", "texture", "material") and tok not in [x.lower() for x in search_terms]:
                    search_terms.append(tok)
        for idx, q in enumerate(search_terms):
            if idx >= len(queries) and hits:
                break
            params = urllib.parse.urlencode({"q": q, "type": t, "limit": str(max(1, min(limit, 10)))})
            data = _http_json(f"https://ambientcg.com/api/v2/full_json?{params}", timeout=timeout)
            for a in data.get("foundAssets") or []:
                aid = str(a.get("assetId") or "")
                if not aid or aid in seen:
                    continue
                seen.add(aid)
                hits.append({
                    "source": "ambientcg",
                    "id": aid,
                    "kind": t.lower(),
                    "title": aid,
                    "license": "CC0 Public Domain",
                    "is_cc0": True,
                    "commercial_ok": True,
                    "login_required": False,
                    "paid": False,
                    "face_count": None,
                    "formats": ["png", "jpg"] if t == "Material" else ["hdr", "exr"],
                    "url": str(a.get("shortLink") or f"https://ambientcg.com/view?id={aid}"),
                    "score": _relevance_score(aid, queries) or 7,
                    "note": "Direct CC0 PBR download, no login",
                })
                if len(hits) >= limit:
                    return hits
    return hits


def search_smithsonian(queries: list[str], limit: int, timeout: float) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    for q in queries:
        quoted = f'"{q}"' if " " in q else q
        si_q = f'online_media_type:"3D Models" AND {quoted}'
        params = urllib.parse.urlencode({"q": si_q, "api_key": "DEMO_KEY", "rows": str(max(1, min(limit * 2, 12)))})
        data = _http_json(f"https://api.si.edu/openaccess/api/v1.0/search?{params}", timeout=timeout)
        rows = ((data.get("response") or {}).get("rows")) or []
        for r in rows:
            rid = str(r.get("id") or "")
            title = str(r.get("title") or rid)
            rel = _relevance_score(title, queries)
            if not rid or rid in seen or rel < 6:
                continue
            seen.add(rid)
            dnr = ((r.get("content") or {}).get("descriptiveNonRepeating")) or {}
            link = str(dnr.get("record_link") or f"https://3d.si.edu/object/3d/{rid}")
            hits.append({
                "source": "smithsonian_3d",
                "id": rid,
                "kind": "model",
                "title": title,
                "license": "CC0 / Open Access (verify record)",
                "is_cc0": True,
                "commercial_ok": True,
                "login_required": False,
                "paid": False,
                "face_count": None,
                "formats": ["glb", "obj", "stl"],
                "url": link,
                "score": rel,
                "note": "Museum 3D scan; verify CC0 badge on Smithsonian record",
            })
            if len(hits) >= limit:
                return hits
    return hits


def search_github(queries: list[str], asset_type: str, limit: int, timeout: float) -> list[dict[str, Any]]:
    ext_clause = (
        "(step OR iges OR urdf OR freecad)"
        if asset_type == "cad"
        else "(glb OR stl OR step OR obj)"
    )
    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    for q in queries:
        gh_q = f"{q} {ext_clause}"
        params = urllib.parse.urlencode({"q": gh_q, "per_page": str(max(1, min(limit, 6))), "sort": "stars"})
        data = _http_json(
            f"https://api.github.com/search/repositories?{params}",
            headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"},
            timeout=timeout,
        )
        for repo in data.get("items") or []:
            fn = str(repo.get("full_name") or "")
            if not fn or fn in seen:
                continue
            seen.add(fn)
            spdx = ((repo.get("license") or {}).get("spdx_id")) or "check_repo_license"
            lic_label, is_cc0, comm_ok = _classify_license(str(spdx))
            hits.append({
                "source": "github",
                "id": fn,
                "kind": "repo",
                "title": fn,
                "license": lic_label,
                "is_cc0": is_cc0,
                "commercial_ok": comm_ok,
                "login_required": False,
                "paid": False,
                "face_count": None,
                "stars": repo.get("stargazers_count"),
                "formats": ["repo"],
                "url": str(repo.get("html_url") or f"https://github.com/{fn}"),
                "score": _relevance_score(fn, queries, str(repo.get("description") or "")) or 5,
                "note": (str(repo.get("description") or "")[:90]),
            })
            if len(hits) >= limit:
                return hits
    return hits


def build_web_fallback_queries(queries: list[str], asset_type: str) -> list[dict[str, str]]:
    q0 = queries[0] if queries else ""
    base = [
        {"platform": "Fab (Free)", "access": "free login", "query": f'site:fab.com "{q0}" free downloadable 3D'},
        {"platform": "GrabCAD (CAD/STEP)", "access": "free login", "query": f'site:grabcad.com/library "{q0}" step OR iges'},
        {"platform": "Thingiverse (STL)", "access": "no login/free", "query": f'site:thingiverse.com "{q0}"'},
        {"platform": "MakerWorld / Thangs", "access": "free login", "query": f'(site:makerworld.com OR site:thangs.com) "{q0}" free 3mf OR stl'},
        {"platform": "CGTrader / Free3D", "access": "free login", "query": f'(site:cgtrader.com/free-3d-models OR site:free3d.com) "{q0}"'},
        {"platform": "Quaternius / Kenney (CC0)", "access": "CC0 no login", "query": f'(site:quaternius.com OR site:kenney.nl) "{q0}"'},
        {"platform": "NASA / NIH 3D (Science)", "access": "PD/free", "query": f'(site:science.nasa.gov/3d-resources OR site:3d.nih.gov) "{q0}"'},
        {"platform": "TraceParts / McMaster (Std CAD)", "access": "free login", "query": f'(site:traceparts.com OR site:mcmaster.com) "{q0}" step'},
    ]
    if asset_type == "cad":
        return [base[1], base[7], base[3], base[2]]
    if asset_type == "print":
        return [base[2], base[3], base[1], base[6]]
    if asset_type in ("material", "hdri"):
        return [
            {"platform": "ambientCG / Poly Haven", "access": "CC0 no login", "query": f'(site:ambientcg.com OR site:polyhaven.com) "{q0}" CC0'},
            {"platform": "BlenderKit (Free)", "access": "free login", "query": f'site:blenderkit.com "{q0}" free material'},
        ]
    return base


def _format_md(payload: dict[str, Any]) -> str:
    lines = [
        f"### Public 3D Asset Search: `{', '.join(payload['queries'])}` (total={payload['total']})",
        "Sources: " + ", ".join(f"{k}={v}" for k, v in payload["sources_status"].items()),
        "",
    ]
    if not payload["results"]:
        lines.append("_No API hits. Try broader English synonyms (`--alt`) or run the web fallback queries below._")
    else:
        lines.append("| # | Source | Title | License | Login | Faces | Formats | URL |")
        lines.append("|---:|---|---|---|---|---:|---|---|")
        for idx, r in enumerate(payload["results"], 1):
            faces = str(r["face_count"]) if r.get("face_count") is not None else "-"
            fmts = ",".join(r.get("formats") or [])[:22]
            login = "free-login" if r.get("login_required") else "no-login"
            title = r["title"].replace("|", "/")[:42]
            lines.append(f"| {idx} | {r['source']} | {title} | {r['license'][:24]} | {login} | {faces} | {fmts} | {r['url']} |")
    lines.append("")
    lines.append("Fallback `search_web` queries:")
    for w in payload["web_fallback_queries"]:
        lines.append(f"- **{w['platform']}** ({w['access']}): `{w['query']}`")
    return "\n".join(lines)


def main() -> int:
    # Windows UTF-8 stdout safety
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    p = argparse.ArgumentParser(description="Search verified free/CC0/open public 3D asset APIs in parallel.")
    p.add_argument("query", help="Primary search query (prefer English; pair Chinese terms with --alt).")
    p.add_argument("--alt", action="append", default=[], help="Additional synonym/translated query (repeatable).")
    p.add_argument("--type", dest="asset_type", choices=["all", "model", "cad", "print", "material", "hdri"], default="all")
    p.add_argument("--sources", default="", help="Comma-separated subset: polyhaven,sketchfab,printables,ambientcg,smithsonian,github")
    p.add_argument("--limit", type=int, default=8, help="Max items per source (default 8, max 20).")
    p.add_argument("--max-total", type=int, default=18, help="Max total sorted results emitted (default 18).")
    p.add_argument("--cc0-only", action="store_true", help="Keep only CC0 / Public Domain items.")
    p.add_argument("--timeout", type=float, default=8.0, help="Per-request HTTP timeout in seconds.")
    p.add_argument("--format", dest="fmt", choices=["json", "md"], default="md", help="Stdout format (default compact md).")
    p.add_argument("--out", default="", help="Optional path to write full JSON output.")
    args = p.parse_args()

    limit = max(1, min(args.limit, 20))
    queries = _dedupe_queries(args.query, args.alt)
    if not queries:
        print("Error: empty query", file=sys.stderr)
        return 2

    default_sources = {
        "all": ["polyhaven", "sketchfab", "printables", "ambientcg", "smithsonian", "github"],
        "model": ["polyhaven", "sketchfab", "smithsonian", "printables", "github"],
        "cad": ["github", "printables"],
        "print": ["printables", "sketchfab", "smithsonian", "github"],
        "material": ["polyhaven", "ambientcg"],
        "hdri": ["polyhaven", "ambientcg"],
    }[args.asset_type]

    selected = [s.strip().lower() for s in args.sources.split(",") if s.strip()] if args.sources else default_sources

    tasks: dict[str, Any] = {
        "polyhaven": lambda: search_polyhaven(queries, args.asset_type, limit, args.timeout),
        "sketchfab": lambda: search_sketchfab(queries, limit, args.cc0_only, args.timeout),
        "printables": lambda: search_printables(queries, limit, args.timeout),
        "ambientcg": lambda: search_ambientcg(queries, args.asset_type, limit, args.timeout),
        "smithsonian": lambda: search_smithsonian(queries, limit, args.timeout),
        "github": lambda: search_github(queries, args.asset_type, limit, args.timeout),
    }

    t0 = time.perf_counter()
    results: list[dict[str, Any]] = []
    status: dict[str, str] = {}
    active = [s for s in selected if s in tasks]
    if active:
        with cf.ThreadPoolExecutor(max_workers=len(active)) as pool:
            futs = {pool.submit(tasks[s]): s for s in active}
            for fut in cf.as_completed(futs):
                src = futs[fut]
                try:
                    hits = fut.result()
                    if args.cc0_only:
                        hits = [h for h in hits if h.get("is_cc0")]
                    results.extend(hits)
                    status[src] = f"ok:{len(hits)}"
                except urllib.error.HTTPError as exc:
                    status[src] = f"err:HTTP{exc.code}"
                except Exception as exc:
                    status[src] = f"err:{type(exc).__name__}"

    results.sort(key=_rank_key)
    trimmed = results[: max(1, args.max_total)]
    payload = {
        "queries": queries,
        "asset_type": args.asset_type,
        "cc0_only": args.cc0_only,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        "total": len(results),
        "sources_status": dict(sorted(status.items())),
        "results": trimmed,
        "web_fallback_queries": build_web_fallback_queries(queries, args.asset_type),
    }

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.fmt == "json":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(_format_md(payload))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
