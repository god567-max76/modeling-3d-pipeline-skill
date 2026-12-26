# L2 / L3 生产级流水线（自 v1 完整保留）

> **仅当用户需求卡判定为 L2（展示级写实）或 L3（打印制造 / CNC / 引擎资产 / 角色）时加载本文件。** L0/L1 概念可视化任务请勿套用本文重型门槛。

## Mandatory Speed + Quality Iron Laws

1. **Headless Blender CLI only for scripted builds/renders.** Run Blender via `blender --background --factory-startup --python <script.py>` (use `powershell -ExecutionPolicy Bypass -File ... _run_blender.ps1` named mutex wrapper when parallel subagents share the GPU). Do NOT drive complex multi-stage builds through live GUI MCP (`read_factory_settings` drops the socket).
2. **Discrete GPU auto-select + safe compositor.** Use `blender_hip_render_kit.enable_gpu(scene)` (prefers discrete `OPTIX`/`CUDA`/`HIP`/`METAL`/`ONEAPI` GPU and disables iGPU, falling back to CPU). Set `scene.render.use_compositing = False` and `scene.compositing_node_group = None` to prevent Blender 5.x empty-node black frames. NEVER call paid cloud tools (`render_cloud`, `generate_3d`, `generate_image`, `generate_video`) unless explicitly requested.
3. **Single source of truth for manufacturing.** Keep `unified-cad` as the sole 3MF/DXF source for CAD parts; never feed Blender visual bevels back into a CAD 3MF. For Blender-born organic prints, export modifier-applied triangulated OBJ scaled `×1000` (mm), keeping `<= 95k` tris and `<= 16 MiB`, then audit with `unified-cad` `cad_audit(paths=[...], weld=true, repair=true, export_format="3mf")`.
4. **Decouple Cycles `.blend` from distributable `.glb`.**
   - Always set `m.diffuse_color`, `m.metallic`, `m.roughness`, and `VIEW_3D` `shading.type = 'MATERIAL'` (`use_scene_world = False`) before saving `.blend` so opening the file never shows gray clay.
   - Procedural Cycles nodes (`Noise`/`Wave`/`AO`/`Pointiness`/`Brick`) export as solid white in glTF 2.0. Always export glTF-native `Principled BSDF` (`baseColorFactor` or embedded `baseColorTexture` + `normalTexture`).
5. **Choose the right GLB strategy (`blender_pbr_bake_glb.py`):**
   - **S1a (`0.62 s`, `--ao-mode off`)**: Rapid preview/kitbash/CAD drops, or zero-bake NumPy `512²` PBR pipelines (`0.41 s`).
   - **S1b (`4.58–4.95 s`, `--ao-mode fast`)**: Multi-material editable GLBs (`18` meshes preserved) with direct PBR + optional `512²` tileable normals + `samples=4` Vertex AO on hero meshes only (skip bolts/glass/emissive).
   - **S2 Joined 2K Atlas (`6.91 s` verified, `--ao-mode full`)**: Smart UV Pack → **`join()` into 1 mesh BEFORE baking** (`10.9×` faster than unjoined `75.5 s`). Preserves **1:1 Cycles `Pointiness` edge wear + linked `Emission` bands** in **`2` draw calls / `2` materials**.
6. **Weld glTF imports before `Pointiness`, `Subsurf`, or `Bevel`.** Run `bmesh.ops.remove_doubles(dist=1e-5)` + clear custom split normals + `shade_smooth_by_angle()` (or `join_triangles` → creased `SUBSURF` → `WEIGHTED_NORMAL` → `EDGE_SPLIT` for curved products).
7. **Fix every clipping/proportion issue upstream.** Solve rigid mating clearances (`-0.05 mm` slip-fit in `sculta`, `0.0000 m` grounding in `bob`) before importing to Blender. Scale `bob` parts around their **world bbox center** (not origin `(0,0,0)`).
8. **Auto-frame cameras from exact 8-corner world bbox projection.** Never eyeball camera distance — use `blender_hip_render_kit.py` (`margin=1.20–1.28`).
9. **Calibrate Blender 5.3 lighting & `AgX - Punchy` albedos.**
   - Scale area light energy by subject size (`~0.12 m` gearbox → `exposure=-1.25` + wide `95°` softboxes; `~0.32 m` bust → `Key 7.2 W`; `~1.87 m` character → `Key 220 W`).
   - Microfiber `Sheen Weight`: dark cloth/linen `<= 0.22` (charcoal bust `<= 0.08`), ink hair `<= 0.05–0.08`.
   - Keep interior weave/crackle frequencies `46–92` so OIDN doesn't blur them.
   - Never bake `DIFFUSE` for metals — reroute sockets via temporary `ShaderNodeEmission` (`EMIT` bake) and guard unlinked white `Emission Color`.
10. **CAD / Bundled Python for pure-Python audits.** Use `paths.cad_python` (from `scripts/.env_ready.json`) or Blender's bundled Python (`paths.blender_python`) for zero GPU mutex wait.

## 4-Stage Pipeline Contract (L2 / L3)

1. **Stage 1 — Shape & Clearances**: Generate CAD (`sculta`) or parametric multi-part layout (`bob`, separate named solids) or pure Blender organic `bmesh` (`Solidify(use_rim=True)`, closed poles, `recalc_face_normals`). Verify `WT=ok` / `solid_check_passed: true` / `interferences: 0`.
2. **Stage 2 — Headless Blender LookDev**: Save staged `.blend`, weld/smooth geometry, build `AgX - Punchy` shaders, apply preset rig + auto-frame camera, render `48 spp` interior / `64 spp` hero (`OIDN RGB_ALBEDO_NORMAL`, adaptive `0.025`).
3. **Stage 3 — Save Styled Source `.blend`** *(only if requested or needed for lookdev archive)*: Write `diffuse_color` + `metallic` + `roughness` + `VIEW_3D MATERIAL` preview (`use_scene_world = False`), pack external maps.
4. **Stage 4 — Format Export + Mandatory Verification (3-Layer Low-Token QA)**:
   - **Layer 1 (`0 Token`, mandatory first)**: Run `scripts/qa_gate.py check` across all emitted artifacts (`.pipe`, `.glb`, `.3mf`, `.stl`, `.obj`, `.fbx`, `.mp4`, `.gif`, `.png`) and assert exit `0`.
   - **3MF/Print**: `unified-cad` `cad_audit(paths=[...], weld=true, export_format="3mf")` (or `cad_build(..., audit=true, exports=["3mf"])`) confirming `solid_check_passed: true` (`0` boundary/non-manifold/winding). Note SLA resin needs voxel-boolean union if multi-shell.
   - **GLB**: Run `blender_pbr_bake_glb.py`, assert JSON chunk has `0` materials missing both `baseColorFactor` and `baseColorTexture`, render clean re-import check (`640×480` / `640×640`, `24 spp`). Check legacy viewer glass (`alphaMode: "BLEND"`).
   - **FBX**: Re-import into empty Blender scene to assert mesh/tri counts and materials survived.
   - **MP4 (Blender 5.3)**: Set `scene.render.image_settings.media_type = 'VIDEO'` FIRST, then `ffmpeg.format = 'MPEG4'`, `ffmpeg.codec = 'H264'`; assert output file exists and size > 10 KB.
   - **Layer 2 Visual QA (Multi-Angle + Closeup)**: Stitch 2–4 renders via `scripts/qa_gate.py sheet --out contact_sheet.png --size 1024` and delegate inspection to an isolated `research` (`Model="flash"`) subagent returning `<= 5` text-only bullets (do NOT load multiple images into a long main session). See [qa-and-modular-protocol.md](./qa-and-modular-protocol.md).
   - **Layer 3 Big Projects (`>=3` assemblies or `>=25` parts)**: Freeze `assembly_contract.json`, run `scripts/qa_gate.py contract`, and re-run only `failed_modules[]`.

## Reusable Toolkit (`scripts/`)

- `scripts/search_public_assets.py`: Parallel no-API-key search across 6 live public 3D APIs (`polyhaven`, `sketchfab`, `printables`, `ambientcg`, `smithsonian`, `github`), prioritizing CC0/no-login and emitting bilingual web fallback queries.
- `scripts/gen_asset.py`: Zero-token parametric `.pipe` generator for 8 everyday archetypes (`sword`, `stand`, `box_enclosure`, `gear_demo`, `crystal`, `floorplan`, `room_fit`, `exploded_stack`).
- `scripts/blender_batch_runner.py`: Single-launch Blender 5.3 pipeline (`--config job.json`) combining import/CJK `text3d`, weld/smooth, SHA-256 `stage1_geom.blend` cache, 9 procedural `material.preset` options, `transparent_bg`, multi-angle Cycles HIP renders, `stage2_lookdev.blend`, GLB (S1a/S1b/S2 + `ao_domain`), FBX (embedded textures), and H.264 MP4 (`media_type='VIDEO'`, `mp4.mode`: `"orbit"|"turntable"`).
- `scripts/qa_gate.py`: Zero-token deterministic artifact validator (`check`, incl. `.svg`/`.dxf`/`.pdf`/16-bit PNG/STL topology), pure-Python/`numpy` 1–9 panel labeled contact sheet stitcher (`sheet`), modular envelope/seam verifier (`contract`), and SHA-256 incremental build cache (`cache`).
- `scripts/blender_hip_render_kit.py`: Discrete HIP GPU setup, safe compositor off, `AgX - Punchy` + OIDN, 5 presets (`studio_cyclorama`, `studio_light`, `stylized_cel`, `daylight_interior`, `moonlit_chiaroscuro`), `shadow_catcher`, and exact 8-corner bbox `auto_frame_camera` (`sensor_fit="HORIZONTAL"`, default `fstop=0.0`).
- `scripts/blender_pbr_bake_glb.py`: Viewport color fixer + glTF-native PBR exporter (`--ao-mode off|fast|full`, auto-joined atlas for `full`, `Emission` guard) + built-in GLB JSON assertion + optional `--verify-png` re-import render.
