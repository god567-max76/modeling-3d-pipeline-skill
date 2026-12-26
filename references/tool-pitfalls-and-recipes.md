# Tool Pitfalls & Battle-Tested Recipes (`sculta`, `bob`, `Blender 5.3`)

## 1. Blender 5.3 Safety & Rendering Boilerplate

### Cross-Platform Cycles GPU + Safe Compositor + AgX/OIDN
```python
import blender_hip_render_kit as kit
kit.enable_gpu(scene)  # tries OPTIX -> CUDA -> HIP -> METAL -> ONEAPI -> CPU, discrete preferred
scene.cycles.use_adaptive_sampling = True
scene.cycles.adaptive_threshold = 0.025
scene.cycles.use_denoising = True
scene.cycles.denoiser = "OPENIMAGEDENOISE"
scene.cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"
scene.view_settings.view_transform = "AgX"
scene.view_settings.look = "AgX - Punchy"
scene.render.use_compositing = False
if hasattr(scene, "compositing_node_group"):
    scene.compositing_node_group = None
```
- **Deprecation noise (harmless in 5.3):** `Material.use_nodes`, `World.use_nodes`, `Scene.compositing_node_group`, and `CUEW initialization failed` on AMD HIP.
- **Shader node lookups:** Lookup strictly by `.type` (never localized `.name`).
- **`ShaderNodeMix` socket indices:**
  - `data_type = "RGBA"`: Factor=`[0]`, A=`[6]`, B=`[7]`, Result=`outputs[2]`.
  - `data_type = "FLOAT"`: Factor=`[0]`, A=`[2]`, B=`[3]`, Result=`outputs[0]`.
- **Blender 5.3 `Sheen Weight` trap:** Microfiber sheen is much brighter than legacy 3.x — dark cloth/linen `<= 0.22` (close-range bust `<= 0.08`), ink-black hair `<= 0.05–0.08`, blood-crimson cord `<= 0.20`, rubber `0.0`.
- **Blender 5.3 `AgX` linear albedo calibration (especially `< 0.7 m` lights):**
  - Charcoal linen: linear `0.018–0.034`; ink hair: `0.003–0.009`; deep cinnabar lacquer: `0.115–0.220`.
  - `~0.12 m` gearbox → `exposure=-1.25`, `spread=95°–105°`, anodized roughness `0.31–0.42`.
  - Amber LED emission under AgX: `(1.0, 0.14, 0.001)` (`Strength=4.4`) prevents peach/salmon washout.
- **Random-Walk SSS thin walls (< 5 mm):** Default radius `(1.0, 0.2, 0.1)` + `Scale=0.008 m` turns thin sage/celadon ceramic rims peach-tan. Set jade/material-matched radius `(0.32, 0.85, 0.52)` and `Scale < 0.5 × wall_thickness`.
- **OBJ Z-up import:** `bpy.ops.wm.obj_import(filepath=..., forward_axis='Y', up_axis='Z', global_scale=0.001)`.

### Welding Split glTF Vertices & Eliminating Faceting
```python
bm = bmesh.new(); bm.from_mesh(obj.data)
bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
bmesh.ops.join_triangles(bm, faces=bm.faces, angle_face_threshold=math.radians(16), angle_shape_threshold=math.radians(35))
bm.to_mesh(obj.data); bm.free()
# Clear imported split normals before shade_smooth_by_angle or Pointiness!
```
- **Hard-surface machined parts**: `shade_smooth` + `EdgeSplit(32°)` (or `shade_smooth_by_angle(38°)`).
- **Curved revolved/lofted CMF products**: tag sharp + `crease_edge=1.0` above `32–42°` → `SUBSURF(PRESERVE_CORNERS)` → `WEIGHTED_NORMAL(keep_sharp=True)` → `EDGE_SPLIT(use_edge_sharp=True)`.
- **Scaling `bob` imports**: `bob` bakes world coords into mesh vertices (origin `(0,0,0)`). Always scale around the object's **world bbox center**, never `obj.scale` alone.

### NumPy Zero-Bake PNG Double-Gamma Fix
- Writing already-encoded sRGB values into `bpy.data.images.new(..., colorspace='sRGB')` causes Blender `img.save()` to apply a **second** linear→sRGB gamma (bleaches obsidian to silver-gray, walnut to peach!).
- **Fix:** Set `img.colorspace_settings.name = 'Non-Color'` before writing raw sRGB pixels and calling `img.save()`, then **reload** the PNG with `colorspace_settings.name = 'sRGB'`.

### Exact 8-Corner BBox Auto-Framing Sign & Portrait Fix
- Always compute `cam_loc = center + dir_toward_camera * dist` (**`+`**, never `-` — `-` puts camera under floor!). Project all 8 bbox corners onto camera right/up/forward axes and set `dist = max(dist_h, dist_v) * margin` (`margin=1.20–1.28`), and set `cd.sensor_fit = "HORIZONTAL"` so portrait resolutions (`res_x < res_y`, e.g., `768x960`) do not crop sides. `blender_hip_render_kit.is_backdrop_mesh` matches only `kit_*`, `is_kit_backdrop`, or `backdrop_names` (never generic `"floor"`/`"plane"`).

### GLB Baking & Export Traps
1. **`Metallic=1.0` bakes pure black in `DIFFUSE` Color.** Reroute `Base Color`, `Metallic`, `Roughness`, `Emission` into temporary `ShaderNodeEmission` and bake `type='EMIT'`.
2. **Guard unlinked `Emission Color`.** Principled BSDF defaults unlinked `Emission Color` to **white `(1,1,1)`** even when `Emission Strength == 0`! Output `(0,0,0)` whenever `Emission Strength <= 0`, and normalize `Strength=1.0` during bake then restore on atlas BSDF.
3. **S2 multi-object bake bottleneck:** Baking N separate objects runs N× BVH/dilation cycles per map. **Smart UV Pack first, THEN `join()` into one mesh BEFORE baking.**
4. **Vertex AO (`COLOR_0`) + `baseColorFactor`:** Wire `ShaderNodeVertexColor × baseColorFactor` (`MULTIPLY`) and pass `export_vertex_color="MATERIAL"` (check enum dynamically via `rna`). Note `CORNER` domain splits vertices on re-import (`~1.8×`).
5. **Legacy glTF viewer glass:** `KHR_materials_transmission: 1.0` with `alphaMode: "OPAQUE"` turns glass solid in non-transmission viewers; switch to `alphaMode: "BLEND"` (`alpha≈0.22`) if needed.
6. **Box-UV hair normals:** Avoid normal maps on box-UV thin hair strands (causes herringbone ridges).

---

## 2. `bob` DSL Quirks & Best Practices

- MCP `eval` expects **inline script source** (CLI `bob eval --json file.pipe` accepts a file path and returns exact `elapsed_ms`).
- `def f(x) = expr` is **single-expression only** (no `:` blocks).
- No `enumerate()` (use `zip()`), no `*args` unpacking (`join(locks)`, NOT `join(*locks)`), no list slicing (`pts[3:]` → `[pts[3+i] for i in range(len(pts)-3)]`).
- `mat(...)` is a **mesh pipe operator** (`| mat(...)`) and cannot be saved into a variable like `_elm = mat(...)`. Comments use `#` ONLY (NO `//` comments).
- `bevel(all, ...)` takes bare identifier `all` (not `"all"`).
- Non-underscore helper lists (`locks = [...]`) export as separate scene meshes — prefix helpers with `_` (`_locks`).
- Vertical handles curving through an apex twist `sweep()`; use **`loft()`** of horizontal oval rings instead.
- `bob` `shader="wood"` does not bake wood grain into GLB — replace with NumPy axis-aligned textures in Blender.
- **UTF-8 no BOM trap (Windows PowerShell 5.1)**: `Set-Content -Encoding UTF8` adds a BOM that causes `bob` exit **132**! Always write `.pipe` via `[System.IO.File]::WriteAllText(..., New-Object System.Text.UTF8Encoding($false))` or Python `open(..., encoding="utf-8")`.
- **Animated GLB & multi-part export**: Always add `--scene` (`bob eval --scene --out out.glb`). Without `--scene`, `bob` writes only the last part and drops `animations[]`.
- **GIF, `--variant`, `--visibility`, `cad_preview`**:
  - GIF: `bob render --out f.gif --preview --frames 24 --fps 12 script.pipe` (no external ffmpeg needed).
  - Batch variants in one process (`~4 ms/variant`): `bob eval --out-dir DIR --ext glb --variant "explode=0" --variant "explode=0.04" script.pipe` (`DIR` must already exist; **NEVER combine `--render` with `--variant`**).
  - Visibility self-check: `bob eval --json --visibility script.pipe` returns `visible_pixels` & `visible_bbox_px` per part.
  - Interactive link: `cad_preview(path=..., script=..., open_browser=False)` in `unified-cad` (`lan=True` adds phone link; `stop=True` closes cleanly; CLI fallback `bob-live.py --no-open`).
- **No CJK in `bob text3d`**: `text3d()` accepts only ASCII `A-Z 0-9`, Turkish letters, and basic punctuation (`-._:&!?',/+()`). Chinese 3D text MUST use Blender (`blender_batch_runner.py` auto-detects system CJK fonts via `env_paths.find_cjk_font()`, e.g. `msyh.ttc` / `PingFang.ttc` / `NotoSansCJK`).
- **Ternary expression precedence**: Assign pipe result to a helper variable before `a if cond else b` (e.g., `_cut = _body | cut(_quad); _sel = _cut if cut_on else _body`).

---

## 3. Blender 5.3 Video (MP4) & PowerShell Wrapper Tips

- **Blender 5.3 MP4/H.264 API change**: Setting `scene.render.image_settings.file_format = "FFMPEG"` throws an enum error. Set **`scene.render.image_settings.media_type = "VIDEO"`** FIRST (which switches `file_format` to `"FFMPEG"`), then `scene.render.ffmpeg.format = "MPEG4"`, `scene.render.ffmpeg.codec = "H264"`.
- **FBX export**: `bpy.ops.export_scene.fbx(filepath=..., use_selection=False)` works out of the box in 5.3.
- **PowerShell ExecutionPolicy**: Run the GPU mutex wrapper via `powershell -ExecutionPolicy Bypass -File "<project>/_run_blender.ps1" <script.py> [args]`.

---

## 4. `unified-cad` 底层 CAD 内核限制与注意点

- **`unified-cad` 已取消旧版 `sculta-models\` 目录限制**：可直接传入任意绝对路径给 `cad_audit` / `cad_drawing`（内部自动纯 Python 焊接并保留零面积 T 型缝合面）。
- Hard limits: inspect max **16 MiB (`16,777,216 B`)**; repair/3MF max **100,000 tris**; assembly interference max **16 parts** & **100,000 tris**.
- `sculta_compose` limits: max **128 instances**, 1 `base` primitive (`outline`/`stroke` cannot be `base`), `round_box` needs 4 dims, `stroke` path needs 3D triples and sweeps solid ball only, `heightmap` auto-downsamples to `~50×50` voxels.
- `sculta_revolve` forbids non-monotonic Z (no single-pass hollow vessel); `sculta_pipe` is straight vertical cylinder only.
- `sculta_planetary` `ring` carries a pre-rotation (`rotate_deg`) — bake rotation in `sculta_compose` before cutting a cutaway.
- `sculta_fastener` bolt puts head underside at `Z=0` (shank `-L..0`, head `0..+0.65D`); `sculta_flange` and washers are centered on `Z=0`.
- `cad_drawing(mode="plate")`: pocket `(x, y)` is **center** (not corner); native `.STEP` solids use `scripts/occt_cad_runner.py` (`build123d`).
- `cad_audit` single-mesh inspect does **not** detect inter-shell overlaps/self-intersections (fine for FDM multi-shell 3MF; SLA resin needs voxel-boolean union).

---

## 5. Parallel Execution & Pure-Python Runtime

- Bare `python` on Windows may lack `numpy`; run pure-Python QA/audits with `paths.cad_python` or `paths.blender_python` (from `scripts/.env_ready.json`) for zero GPU mutex wait.
- Serialize concurrent headless Blender GPU runs across parallel subagents with a named mutex (e.g. `Global\Antigravity_Blender_GPU_Mutex`, catching `AbandonedMutexException`), leaving `unified-cad`/authoring/QA 100% parallel.
- PowerShell 5.1: use `;` (never `&&`/`||`), `$LASTEXITCODE`, and `WaitMsBeforeAsync: 10000`.
