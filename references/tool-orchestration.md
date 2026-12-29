# 合体引擎 `unified-cad` + `build123d` + `Blender 5.3` 分工与去重规则

## 1. 合体后新架构（5 个统一工具替代 35+ 散落工具）

| 入口 | 底层引擎 | 实测耗时与核心强项 | 不该用在 |
| :--- | :--- | :--- | :--- |
| **`unified-cad` → `cad_build`** | `bob` DSL / `gen_asset.py` / 原生 Windows `manifold3d`（**零 WSL 启动**） | **1 次调用串完**建模→纯 Python 焊接→水密审计→SVG/DXF 剖面→3MF/GLB/STL/OBJ/PNG/GIF→进程内 `qa_gate`（支持 `.svg`/`.dxf`/`.pdf`）；`cad_part` 支持全格式（含 `glb`/`png`）+ `unit_scale` + `planetary` 装配变换干涉审计（阶跃轴 **1.11 s**、原生齿轮 **0.25 s**、`sword` **0.32 s**） | 有机雕刻、电影级渲染、中文立体字、MP4、FBX |
| **`unified-cad` → `cad_audit`** | `manifold3d` + `trimesh` + `fast_simplification` | **任意路径**（无 `sculta-models\` 限制）水密检测/修复/减面/**成对干涉检查**（**15.6 ms**）+ `instances`（`rotate_deg`/`offset`）装配定位 + `.glb`/`.gltf` Y-up→Z-up 自动归一化 + 导出 3MF/STL/OBJ | — |
| **`unified-cad` → `cad_drawing`** | `manifold3d` `slice()` + `ezdxf` + `plate_drawing` | 多平面 SVG/DXF 剖面（**6.4 ms**）+ A3 PDF/DXF/CSV 平板工程图（**488 ms**） | — |
| **`unified-cad` → `cad_motion`** | `slider_crank` / `four_bar` / `cam` / `planetary_motion` / `assembly_motion` | 精确运动学 CSV/视频（**3.0 ms**）；`assembly_motion`（`samples >= 2`）写盘返回 JSON 安全的 `report` + `csv_path` + `diagnostic_png` | — |
| **`unified-cad` → `cad_preview`** | `.glb`/`.gltf` → **`glb_live_preview.py`**；`.pipe` → `bob-live.py` | **自动分流**：写实 `.glb` 走零依赖离线 WebGL2 PBR（支持法线/ORM/clearcoat/sheen/透射 + 条形柔光箱反射 + `Cycles` 原图切换 + 自动剔除 `198.18.*` 代理虚拟网卡）；`.pipe` 概念白模走 `bob-live` | — |
| **`Blender 4.2+/5.x`** | Cycles GPU（OPTIX/CUDA/HIP/Metal）+ `blender_batch_runner.py` | 写实光影、有机/手办/角色、**跨平台中文 3D 立体字**（自动字体查找）、H.264 **MP4**（`orbit`/`turntable`）、**FBX**（内嵌贴图）、烘焙全彩 PBR GLB、`.blend` | L0/L1 概念图/白模/晶体/户型草图 |

> **关键修复与加速**：`unified-cad` 内置 `_LazyMod` + `_LazyToolMap`（可重入 `RLock`，冷导入 **`920 → 537 ms`**）延迟加载 `trimesh`/`ezdxf`；`_weld_vertices` 保留 `bob` 布尔零面积 T 型缝合面并在边界残留时触发微米级边界焊；自动加 `--scene`、去 UTF-8 BOM；Path B 仅在未声明 `units("mm")` 时缩放 `3MF`；进程内调用 `qa_gate.check_paths`（`.venv` 走 Pillow C 快径，1080p PNG **`1,111 → 74 ms`**，Blender 无 PIL 自动回退纯 NumPy）。

### Blender 5.3 Batch Runner 参数速查（`blender_batch_runner.py --config job.json`）
- **Cycles 极速预算**：默认 `max_bounces=6`、`diffuse/glossy=3`、`transmission/transparent=6`、`volume=0`、关焦散、`sample_clamp_indirect=10`、`use_light_tree=True`；多视角（背景显隐一致时）与 MP4 帧间自动启用 `use_persistent_data=True`（进 S2 合模烘焙前强制关闭）；S2 `EMIT` 烘焙用 `max_bounces=1` 且自动跳过均一标量 `Metallic`/`Roughness` 空烘（`v4 medium` 冷跑 `13.73 → 8.12 s`，热缓存 `4.82 → 3.50 s`）。
- **灯光预设 (`preset`) 与审美 (`art_direction`)**：`studio_cyclorama`、`studio_light`、`stylized_cel`、`daylight_interior`、`moonlit_chiaroscuro`；高光风格 `apple_minimal` / `luxury_dark` / `muji_warm` / `editorial_diagram` / `cyber_editorial` / `museum_gallery`（其中前两类与科幻风自动使用细长条形柔光箱拉出丝带高光）。
- **背景与景深**：`transparent_bg: true`（RGBA 透明底 PNG，自动隐藏 `Kit_Floor`）、`shadow_catcher: true`（透明底保留地面投影）、`backdrop_names: [...]`（自定义背景网格名；默认仅识别 `kit_*` 与 `is_kit_backdrop`，绝不误删 `"floor"`/`"plane"`）、`fstop: 0.0`（默认关闭景深模糊，防止小件前后虚化；竖屏自动设 `sensor_fit="HORIZONTAL"` 不裁切）。
- **输入模式与几何库**：硬表面渲染优先由 `unified-cad` / `build123d` 导出后通过 `inputs[]` 导入（不手搓 `bmesh`）；`text3d[]` 处理中文立体字；`blender_script` 与 [blender_geom_kit.py](../scripts/blender_geom_kit.py) 仅用于轻量装配、通用放样/旋转体和展台，**严禁用于手搓雕塑**。
- **材质预设 (`material.preset`)**：`pbr_material_lib.py` 内置 12 套零烘焙无缝 `512²`–`1024²` PBR 贴图（`mirror_edge`、`forged_steel`、`damascus_steel`、`dark_iron`、`aged_bronze`、`brushed_brass`、`lacquered_wood`、`walnut`、`oak`、`pebbled_leather`、`silk_tassel`、`marble_dark`）+ `gem_ruby`；保留兼容预设 `brushed_metal`、`anodized`、`wood_grain`、`ceramic`、`frosted_glass`、`hammered_iron`、`stylized_toon`。
- **导出模式 (`exports.glb.ao_mode`)**：默认 **`"tiled"`**（保留多材质无缝贴图 + `clearcoat`/`sheen`/`transmission`，0 烘焙等待、高清晰度小体积）；可选 `"off"` / `"fast"` / `"full"`。
- **相机局部聚焦**：`renders[].focus_parts: ["Dragon", "Blade"]` 按对象名自动框选 8 角点特写；`qa_gate.py sheet` 自动匹配输入长宽比，消除黑边浪费。

## 2. 切换触发器（极简 2 步决策）

1. **只用 `unified-cad`**：覆盖 L0/L1 全部 + L3 标准机械件/运动学/打印件/工程图（默认优先 `cad_build(cad_part=...)` 走 Windows 原生 `manifold3d`，或 `cad_build(script=.../archetype=...)` 走 `bob` 合体流水线）。
2. **加 `Blender`**：仅当需求命中以下任意一项——电影级写实质感、MP4、FBX、`.blend`、**中文 3D 立体字**、有机手办/角色、或需要 `Pointiness`/AO 烘焙的全彩游戏 GLB。

## 3. 交接格式与注意事项

| 交接路径 | 格式与关键参数 | 必防陷阱 |
| :--- | :--- | :--- |
| `bob ↔ sculta`（已合体） | **直接调 `cad_build` / `cad_audit` / `cad_drawing`**（进程内完成，无需手动倒文件、无需开 Blender 焊接） | — |
| `unified-cad → Blender` | `cad_build(exports=["glb"])`（自动带 `--scene`） | 进 Blender 后仍需 `remove_doubles(1e-5)` + 清 split normals 才能跑 `Pointiness`/Subsurf |
| `Blender → unified-cad` | modifier-applied 三角化 OBJ，`×1000` mm，≤95k tris，直接把路径传给 `cad_audit(paths=[...], export_format="3mf")` | **不再需要拷进 `sculta-models\`**！ |

## 4. 减少重复调用的 6 条硬规则 + L1 极速速查卡

1. **一个母 `.pipe` + `--variant`**：用顶层变量（如 `mode = "assembled"`、`explode = 0.0`、`show_cut = 1`），通过 `bob eval --out-dir DIR --ext glb --variant "mode=exploded" --variant "mode=sections" script.pipe` 单进程批量输出（实测 `4 ms/变体`），不再拆写多个重复文件，也不逐个串行调用 `bob`。
   - **硬避坑**：`--variant` **必须**配对 `--out-dir DIR --ext png|glb|stl|obj`（且 `DIR` 须**提前存在**）；**绝对禁止把 `--render` 和 `--variant` 混用**（会报错！批量出图用 `--ext png` 或调 `cad_build(variants=..., exports=[...])`）。
2. **用 `--visibility` 自动查遮挡**：出图后顺带加 `--visibility` 检查关键部件 `visible_pixels > 0`，省去反复盲调相机角度。
3. **L1 极速预算（2-Shot 规则）**：
   - 第 1 步写完整 `.pipe` → 一次 `bob eval --json --visibility --preview --render chk.png` 检查几何与遮挡；
   - 第 2 步修完全部问题后直接出最终图（`960×720 @ spp=16–24`）或 GIF（`480×360–640×480, 16–24 帧, 12 fps, spp=8–12`）；
   - **禁止**在 L1 上跑 `1600×1200 @ 48 spp` 或连续 5–6 轮微调、**禁止**反复调用 `bob --help` / `bob spec`。
4. **写 `.pipe` 禁 BOM**：PowerShell 写 `.pipe` 一律用 `[System.IO.File]::WriteAllText(..., New-Object UTF8Encoding($false))` 或 Python `open(..., encoding="utf-8")`（或直接用 `write_file`），避免 `bob` exit 132。
5. **Blender 全步骤合并单脚本**：导入、焊接、材质、布光、渲染、导出（PNG/MP4/FBX/GLB）一次启动完成，减少 GPU 互斥排队和冷启动开销；并发时统一用 `powershell -ExecutionPolicy Bypass -File ... _run_blender.ps1`。
6. **交付即停，升级原地迭代**：不主动升级到 L2/L3；用户要求升级时基于原脚本继续叠加，不推倒重来。

### Bob 1.1.1 极速语法速查（无需再调 `bob --help` / `bob spec`）
- **单位与坐标系**：Z 向上，米（m，可写 `units("mm")` 切毫米），角度（deg）。居中创建；`z0=` 把底面放到指定高度；`at=(x,y,z)` 或 `at=[点列表]`。
- **注释与材质语法硬规则**：**只能用 `#` 写注释（严禁 `//` 注释！）**；`mat(...)` 是**管道后缀算子（必须写成 `| mat(...)`）**，**不能赋值给变量**（如 `_m = mat(...)` 会报错）。
- **常用实体**：`box(sx,sy,sz)`、`cyl(r,h,axis=z)`、`pipe(ro,ri,h)`、`sphere(r)`、`cone(r0,r1,h)`、`extrude2d(pts,h,holes=)`、`revolve([(r,z),...])`、`tube(pts,r=)`、`text3d("ASCII",size=,depth=)`（**无中文**）。
- **常用操作**：`| add(b)` / `cut(b)` / `intersect(b)`（或 `+` `-` `*`）、`move(x,y,z)`、`rot(rx,ry,rz)`、`bevel(all,w,segs=2)`（`all` 为裸标识符无引号）、`| mat("preset"|color=(r,g,b),metallic=,roughness=)`。
- **换行与表达式坑**：管道续行 `|` 放行首；三元式先赋临时变量 `_sel = a if c else b` 再管道；非导出辅助变量加 `_` 前缀；`def f(x) = expr` 只能单行；无 `enumerate()` 和列表切片；**无中文字符**。
- **CLI 一行搞定（单次构建 vs `--variant` 批出，二选一绝不混用 `--render` 与 `--variant`）**：
  - 单次构建：`bob eval --json --visibility [--scene] [--out f.glb|.stl|.obj] [--render f.png|.gif] [--size 960x720] [--spp 20] [--frames 20 --fps 12] script.pipe`
  - 变体批出：`bob eval --json --visibility [--scene] --out-dir DIR --ext glb [--ext png] --variant "k=v" script.pipe`（`DIR` 须预先存在，勿加 `--render`）

## 5. 小 / 中 / 大 全规格差异化极速路径

| 维度 | 小任务（L0 / L1 / 单体修改） | 中任务（L2 展示/道具/中文立体字/视频） | 大任务（L3 ≥3 总成 / ≥25 部件 / 角色 / 多房间） |
| :--- | :--- | :--- | :--- |
| **确认** | 1 轮 3–4 题（迭代修改只做一行确认） | 1 轮 4 题 | 1 轮 4 题 + 一句话复述契约与交付清单 |
| **几何加速** | 优先 `scripts/gen_asset.py`（8 类：剑/手机支架/外壳/齿轮/晶体/户型/房间尺度/爆炸堆叠）；否则套 `templates/` | `bob` / `gen_asset.py` / `sculta` / Blender 中文 `text3d` | 主会话只写 `assembly_contract.json`，并行短上下文子智能体分建模块 |
| **执行器** | **`cad_preview(path=..., script=..., open_browser=False)`** 一步写文件+校验+开链接（免分步 `write_file`+`eval`；CLI 回退 `bob-live.py`） | **`scripts/blender_batch_runner.py --config job.json`** 1 次冷启动完成导入/焊接/材质/多视角 PNG/GLB/FBX/MP4（带 `stage1_geom.blend` SHA-256 缓存） | `qa_gate.py cache` 增量跳过未改模块 + `blender_batch_runner.py`（`ao_mode="full"` 合模 2K 图集） |
| **委派策略** | 主对话 `> 80k` token 时委派短上下文 `flash` 子智能体（省 80%+ 缓存重读）；否则主会话 1–2 轮直出 | 主会话编排，重构建或 QA 图像审阅委派短上下文子智能体 | 并行模块子智能体 + 统一 GPU 互斥锁 `_run_blender.ps1` |
| **质控门槛** | `qa_gate.py check`（0 Token，含 `.svg`/`.dxf`/`.pdf`/16-bit PNG/`--require-watertight`） | `qa_gate.py check` + `sheet`（1–9 张）+ `flash` 视觉审查员 | `qa_gate.py cache` + `contract` + `check` + `sheet`（1–9 张）+ `flash` 视觉审查员 + `cad_audit` |
