# Domain Playbooks & Empirical Benchmarks (6 Verified Projects)

Reference benchmarks measured locally on the author's workstation (**AMD Radeon RX 9060 XT HIP**, **Blender 5.3.0**, **sculta MCP**, and **bob** on Win10/11 PowerShell 5.1); actual speed varies with hardware.

---

## 1. Cross-Domain Quantitative Summary

| # | Domain / Project | Winning Chain | Build Time | Hero Render Time | GLB Pipeline & Size | Watertight / QA |
| :-: | :--- | :--- | ---: | ---: | ---: | :--- |
| 1 | **Mechanical CAD & 3D Print** (Planetary Gearbox 4:1, 28 parts, 39.4k tris) | `sculta` → Blender CLI | ~2 s (`sculta` compute) | `4.09 s` (`960×720`, 64 spp warm) | S1-direct + `256²` norm: **`0.42 s`**, `1.56 MB`, 7 mats (0 miss) | `sculta_inspect` PASS, 0 interferences, **4× 3MF WT** |
| 2 | **Industrial Product CMF** (Gooseneck Kettle + Base, 19 parts, 97.2k tris V2) | `bob` → Blender CLI | `12.05 ms` (`bob` eval) + `0.33 s` smooth | `4.48 s` (`960×960`, 64 spp) | Zero-bake NumPy `512²` (9 PNGs): **`0.41 s`**, `3.66 MB`, 8 mats (0 miss) | 19/19 `WT=ok`, 0 faceting, 0 double-gamma |
| 3 | **Architecture & Furniture** (Neo-Chinese Tea Corner, 91 parts, 11.2k tris) | `bob` → Blender CLI | `36 ms` (`bob` eval) + `0.18 s` axis-UV | `3.34 s` @ 48 spp / `3.82 s` @ 64 spp (`960×720`) | Zero-bake NumPy `512²` (14 PNGs): **`0.84 s`**, `2.36 MB`, 8 mats (0 miss) | 91/91 `WT=ok`, `0.0000 m` flush, 77 planks axis-aligned |
| 4 | **Game Prop / Tactical Core** (Plasma Lantern, 18 parts, 47.2k tris) | `sculta` + `bob` → Blender CLI | <1 s (`sculta`) + `2.11 s` (`bob` incl. render) | `4.46 s` (`960×960`, 64 spp) | **S1a**: `0.62 s`/`2.27 MB`; **S1b**: **`4.95 s`/`2.57 MB`**; **S2 2K**: `75.5 s`/`6.58 MB` | 18/18 `WT=ok`, `-43%` verts welded, 0 miss all 3 |
| 5 | **Organic Bust & Reverse Print** (Warrior Bust 32 cm, 19 parts, 70.4k tris) | Pure Blender Python → `sculta_3mf` | `0.11 s` (`bmesh` + mods) | `4.04 s` (`768×960`, 64 spp) | Zero-bake NumPy `512²` (10 PNGs): **`0.65 s`**, `2.94 MB`, 8 mats (0 miss) | **Pre-repair PASS**: 0 open/nm/wind/degen, 2× 3MF |
| 6 | **Hero Character** (Li Xingyun 1.87 m, 70 parts, 452.9k eval faces) | `bob` (+ Py hero OBJs) → Blender CLI | 8-script pipeline | `9.5–11.7 s` (`1080×1536`, 96 spp warm) | Full baked + 70-mesh AO (`12 spp`): `~80 s`, `26.36 MB`, 22 mats (0 miss) | 70/70 `WT=ok`, 6 stills + packed `.blend` |

---

## 2. Playbook 1 — Mechanical CAD & 3D Print (`sculta` → Blender CLI)

1. **Author strictly in millimeters inside `sculta`**:
   - Use `sculta_planetary`, `sculta_bearing`, `sculta_flange`, `sculta_fastener`, `sculta_compose` (SHCS bolts, ribs, cooling grooves, text engraving, 90° cutaway).
   - **Slip-fit clearance**: model `-0.05 mm` radial shaft clearance to eliminate polygon facet chordal overlap (`segments=64` vs `96`).
   - **Cutaway alignment**: `sculta_planetary` `ring` carries a pre-rotation (`rotate_deg`). Bake that rotation inside `sculta_compose` BEFORE cutting a cutaway quadrant.
2. **Verify & emit fabrication outputs from `sculta` only**:
   - `sculta_inspect` on intact parts; `sculta_assemble` (≤16 parts, ≤100k tris) for interference audit; `sculta_3mf` for millimeter prints; `sculta_section` for DXF/SVG cross-sections; `sculta_plate_drawing` for A3 PDF/DXF/CSV/STL/3MF (*pocket `(x, y)` is CENTER*).
   - `sculta_render` caveat: `TOP` quadrant shoots from `-Z` (underneath). Use Blender for top/marketing views.
3. **Bridge to Blender (`global_scale=0.001`)**:
   - Import OBJs with `bpy.ops.wm.obj_import(..., forward_axis='Y', up_axis='Z')`.
   - `shade_smooth` + `EdgeSplit(32°)`. Split `sculta_bearing` connected islands via `bmesh` to assign chrome balls vs brushed rings. Color recessed engraved floors by Z-band polygon selection.
   - Compact `~12 cm` lighting: `exposure=-1.25`, wide `95°–105°` softboxes, `Mat_Anodized_* Roughness = 0.31–0.42`, no mirror-angle rim light on flat `+Z` metal flanges.
   - Fast GLB export: glTF-native `Principled BSDF` + `256²` tileable brushed normal PNG (~0.42 s).

---

## 3. Playbook 2 — Industrial Product CMF (`bob` → Blender CLI)

1. **Skip `sculta` for swept/hollow vessels**: `sculta_revolve` enforces strictly increasing Z; `sculta_pipe` is straight-only. Build in `bob` (`revolve` + `spline` `tube` + inner bore `cut`). Use `loft()` of horizontal oval rings instead of `sweep()` on vertical handles to prevent tangent flip.
2. **Zero-facet Blender curved-surface upgrade**:
   - `remove_doubles(1e-5)` → `recalc_face_normals` → `join_triangles(angle_face=16°, angle_shape=35°)` → tag sharp & `crease_edge=1.0` (`32–42°`) → `SUBSURF(PRESERVE_CORNERS)` → `WEIGHTED_NORMAL(keep_sharp=True)` → `EDGE_SPLIT(use_edge_sharp=True)`.
3. **Zero-bake NumPy `512²` PBR maps (0.21 s)**:
   - Save raw sRGB NumPy arrays under `colorspace='Non-Color'`, reload as `'sRGB'` (prevents double-gamma bleach).
   - Map anisotropic wood grain with cylindrical UV (`V` along grip axis) / cross-plank UV on finials; polar radial UV (`U=angle, V=radius`) on lathe-brushed brass dials.
4. **Studio cyclorama rig**: Curved L-sweep matte dark backdrop (`Base Color=(0.020, 0.022, 0.027)`, `R=0.80`) + 3 narrow tall `AREA` strip softboxes + soft fill (`Key 28 W`, `Rim 38 W`, `Top 16 W`, `Fill 3.2 W`, `exposure=-0.35`).
5. **Amber LED under `AgX - Punchy`**: Shift green/blue sharply down `(1.0, 0.14, 0.001)` (`Strength=4.4`) so glow doesn't wash peach/salmon.

---

## 4. Playbook 3 — Architecture & Furniture (`bob` → Blender CLI)

1. **Dimensional layout in `bob`**: Keep EVERY structural wood member (legs, rails, aprons, slats) as a **separate named solid** (do not `join()` orthogonal beams). Boolean-cut window/cavity openings cleanly; verify `WT=ok` and exact `0.0000 m` clearances (`teapot/cups -> slat`).
2. **Auto-Plank-Axis Wood Grain (0 cross-grain zebra artifacts)**:
   - Compute world-bbox extents `(dx, dy, dz)` → `axis_idx = argmax(dx, dy, dz)`.
   - **Cycles**: reuse 3 material variants `Mat_Wood_{X,Y,Z}` with `Object Info.Random` slice offset & `0.91..1.09` tone shift.
   - **GLB**: generate seamless PNGs with fibers strictly along horizontal `U`; box-project `coords[axis_idx] → U`, perpendicular width `→ V` (end-grain cap `2×` perp), plus deterministic per-name hash UV offset.
   - *(Caveat: rotated angled furniture skews world-AABB grain — use local matrix or PCA OBB if not axis-aligned.)*
3. **Interior Denoising Recipe (`OIDN RGB_ALBEDO_NORMAL`, adaptive `0.025`)**:
   - **48 spp** (`3.34 s` warm) matches **64 spp** (`3.82 s` warm) visually; iterate at 48 spp, render final stills at 64 spp.
   - Lower procedural weave/crackle frequencies (`tatami: 46`, `linen: 92`, `celadon: 52`) — frequencies `>= 150` get blurred away by OIDN.
   - **Thin-walled (<5 mm) ceramic SSS**: override Blender default red-dominant `(1.0, 0.2, 0.1)` Random-Walk radius → e.g. jade `(0.32, 0.85, 0.52)`, `Scale < 0.5 × wall_thickness` (`0.0012 m`).
   - Add `WindowSkyBackdrop` (`Emission 3.1`, `visible_shadow=False`) behind window openings so exterior views never show muddy gray horizon.

---

## 5. Playbook 4 — Game Prop & GLB Strategy Decision (`sculta` + `bob` → Blender CLI)

1. **Hybrid authoring**: Generate real `sculta_fastener`/`sculta_flange` hardware in mm (note: `sculta_fastener` bolt puts head underside at `Z=0`, flange/washer centered at `Z=0`), assemble in `bob` (`eval` confirms `WT=ok`).
2. **Blender cleanup**: `remove_doubles(1e-5)` + clear split normals + `shade_smooth_by_angle()` (`38°` metal, `55°` rubber/glass) BEFORE any `Pointiness` wear shader.
3. **GLB Export Strategy Decision Matrix** (head-to-head on 47.2k-tri prop):

| Strategy | Bake / Total Time | GLB Size | Draw Calls / Mats | When to Use |
| :--- | ---: | ---: | ---: | :--- |
| **S1a (`--ao-mode off`)** | **`0.62 s`** | `2.27 MB` | `18 / 9` | Rapid preview, CAD drops, scenes with real-time SSAO |
| **S1b (`--ao-mode fast`, DEFAULT)** | **`4.95 s`** (**15.3× faster** than S2) | `2.57 MB` | `18 / 9` | Hero props, WebGL/AR, desktop games needing crisp tiling normals + grounded AO |
| **S2 Unjoined** (17 separate objs, 2K Atlas) | `75.5 s` *(anti-pattern!)* | `6.58 MB` | `2 / 2` | Never run unjoined — N× redundant BVH/dilation passes |
| **S2 Joined** (`blender_pbr_bake_glb.py --ao-mode full`, **Pack → Join → Bake**) | **`6.91 s`** (**10.9× faster!**) | **`5.97 MB`** | **`2 / 2`** (**9× fewer**) | **Best hero/shipping GLB** — preserves 1:1 `Pointiness` wear + linked cyan emission bands |

4. **Glass & Emission in glTF**: `KHR_materials_transmission: 1.0` renders solid opaque in legacy viewers lacking the extension — swap to `alphaMode: "BLEND"` (`alpha≈0.22`) if targeting legacy viewers. For `S1` emissive bands, keep green floor `>= 0.78` sRGB if targeting pure cyan under `AgX - Punchy`.

---

## 6. Playbook 5 — Organic Bust & Reverse Print (`Blender Python` → `sculta_3mf`)

1. **Use pure Blender Python when organic detail dominates**: arbitrary RNG lock clumping, collision push-out (`push_outside_cloak`), V-faceted sculpted mask ridges, `Solidify(use_rim=True)` + `Subsurf(1)` (`70.4k` tris in `0.11 s`!). Optionally sketch a 30-line `bob` silhouette first if uncertain of proportions.
2. **Watertight-by-construction rules for reverse 3D printing**:
   - Shells: `Solidify(use_rim=True)`.
   - Hair locks/tubes: closed poles at root & tip.
   - Run `recalc_face_normals` outward; cap total exported tris `<= 95k` (`<= 16 MiB` OBJ, `×1000` mm scale).
   - Stage basename (legacy `sculta_inspect` workflow; superseded by arbitrary-path `unified-cad cad_audit`) → `sculta_repair` only if flagged → `sculta_3mf`.
   - **Caveat**: `sculta_inspect` does **not** detect inter-shell overlaps/self-intersections (`104` intersecting shells in bust) and sums signed volumes; FDM slicers handle multi-shell manifold 3MFs cleanly, while SLA resin slicers need voxel-boolean union first.
3. **Avoid box-UV normal maps on thin hair ribbons**: creates herringbone ridge artifacts; use base-color-only strand texture (or strip UVs along length).

---

## 7. Playbook 6 — Complex Multi-Part Hero Character (`bob` → Blender CLI)

1. Lock handedness/asymmetry, proportions, armor-vs-cloth clearances, weapon scabbard hang clearance, and all rigid seams in `bob` (`70/70 WT=ok`, ~5 s per iteration). Export hero smooth reliefs via Catmull-Rom Python OBJs (avoid `sculta_compose` heightmaps, which downsample to ~50×50 voxels).
2. Stage headless Blender scripts: `01_import` → `02_sculpt_upgrade` (draped cowl, tapered hair ribbons, 3-joint articulated hands, polar hat UV, wet plinth) → `03_shaders` (`AO`, `Pointiness`, `Random Per Island`, `Bevel`, low `Sheen`) → `04_lighting_cameras` → `05_render_export` → `07_qa_polish` (always keep `_pre_polish.blend` backup!) → `08_bake_glb`.
3. Mandatory 5-angle QA: Hero 3/4, tight head/chest closeup, waist/hand closeup, back 3/4 (part hair around back relief!), right/left armor profile, plus weapon macro.

---

## 8. v2 / v2.1 Intent-First Workflow Benchmark (14 Classic Directions, 2026-12-25)

All 14 directions executed end-to-end (`Intent Gate → Simulated Novice User → v2 Builder → Read-Only Judge`). Pre-optimization baseline = `baseline_dryrun.md` (**0/14** mandatory asks, **6/14** missing matrix rows, **14/14** unnecessary heavy defaults) + Stepped-Shaft real data (**8.5 min / 33 MCP modeling calls / 0 asks**).

| Direction | Level | Winning Tool Chain | v2 → v2.1 Modeling Calls (`b/s/bl`) | Score | Over/Under |
| :--- | :-: | :--- | :---: | :-: | :-: |
| U1 Engineering Drawing (`E01`) | L1 | `bob` (`--variant`) | `6 → 3` (**-91% vs shaft 33!**) | 9.5–10/10 | 0 / 0 |
| U2 Geometry Hex Section (`E02`) | L1 | `bob` (GIF + PNG) | `20 → 5` (**-75%**) | 10/10 | 0 / 0 |
| U3 Mechanism Principle (`E03`) | L1 | `bob` (GIF) | `18` | 10/10 | 0 / 0 |
| S4 Exploded Vise (`E04`) | L1 | `bob` (`--variant`) | `9` | 10/10 | 0 / 0 |
| F1 FDM Phone Stand (`E05`) | L3 | `bob` → `sculta_inspect`/`3mf` | `4 bob + 3 sculta` | 10/10 | 0 / 0 |
| R4 Room Layout Check (`E06`) | L1 | `bob` (whitebox) | `24 → 6` (**-75%**) | 10/10 | 0 / 0 |
| S1 Bluetooth Speaker (`E07`) | L2 | `bob` → `Blender` (PNG+MP4) | `5 bob + 3 bl` | 10/10 | 0 / 0 |
| R1 Game Treasure Chest (`E08`) | L3 | `Blender` (FBX+GLB) | `3 bl` | 10/10 | 0 / 0 |
| U4 NaCl Crystal (`E09`) | L1 | `bob` (`live_preview`) | `7` (`2.4 min`) | 9.5/10 | 0 / 0 |
| F2 Chibi Figurine Print (`E10`) | L3 | `Blender` → `sculta_inspect`/`3mf` | `3 bl + 4 sculta` | 10/10 | 0 / 0 |
| S6 Chinese 3D Text (`E11`) | L2 | `Blender` (`msyh.ttc`) | `2 bl` | 10/10 | 0 / 0 |
| S3 2B1L Floorplan (`E12`) | L1 | `bob` (white maquette) | `26 → 7` (**-73%**) | 9.6–10/10 | 0 / 0 |
| ITER Edit Existing Tea Desk (`E13`) | L1 | `bob` (copy + edit) | `3` (**0 re-asks, 98 s!**) | 10/10 | 0 / 0 |
| ONBOARD Zero-Info Novice (`E14`) | L1 | `bob` (guided toy) | `20` | 9.0/10 | 0 / 0 |

**Headline KPIs:** Avg match score **`9.89/10`** (v2) / **`9.78/10`** (v2.1 rerun subset), novice readability **`100.0%` (0/52 unreadable)**, routing **`14/14`**, overbuild **`0/14`**, underbuild **`0/14`**. **Key speed takeaway:** With the L1 **2-Shot Rule + Bob Quick Cheat Sheet**, `bob` calls drop **`19.0 → 5.25` (-72.4%)** and total tool calls drop **`45.0 → 22.8` (-49.4%)**; remaining wall-clock (`~2.4–5.2 min`) is mostly LLM reasoning & host review latency rather than `bob` compute (`4–500 ms`).
