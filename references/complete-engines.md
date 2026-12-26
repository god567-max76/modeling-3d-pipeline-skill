# 本地开源扩展引擎（OCCT `.STEP` + 有机四边面 + `MPFB2`）

> **原则**：全部 **100% 开源免费、纯本地 GPU/CPU 可运行（自动选择 OPTIX/CUDA/HIP/Metal/oneAPI 或 CPU 回退，适配 16 GB+ 内存）、无头 CLI / Python AI 可直接调用**。零付费云调用，零 CUDA 强依赖。

---

## 1. 四大新增完全体引擎速查

| 引擎 | 运行环境 / 路径 | 适用题材 | 核心优势 |
| :--- | :--- | :--- | :--- |
| **`build123d`（OpenCASCADE OCCT B-Rep/NURBS）** | 隔离 venv（`paths.occt_python`，默认 `~/.local/share/cad-occt/.venv`）+ `scripts/occt_cad_runner.py` | 工业外壳、风道放样、人体工学手柄、旋压瓶体、CNC 加强筋支架、**原生 `.STEP` 读写**、概念车顺滑多截面 Loft | **真 NURBS 放样/扫掠/圆角/抽壳**，导出 **`.step`**（SolidWorks / FreeCAD / CNC 可直接编辑）+ `.stl` + `.brep` |
| **`organic_quad_builder.py`（`creature` / `remesh`）** | `<paths.blender> --background --factory-startup --python ...` | 怪兽/龙/四足兽/人形/Q 版体块初稿、**脏三角面一键转干净四边面** | `Skin + Subsurf + Voxel Remesh + Quadriflow`，实测 **100% 纯四边面（`quad_ratio=1.0`）**，耗时 **0.87–1.51 s** |
| **`MPFB2`（MakeHuman Blender 官方扩展）** | `<paths.blender> --background`（**勿加 `--factory-startup`！**）+ `--mode mpfb_human` | 写实/半写实角色素体（性别/身高/体重/肌肉/年龄/比例）+ **自带 165 骨标准骨骼** | 实测 **0.61 s** 直出 **`18,486` 纯四边面带骨人体 `.glb`**（100% 离线开源 CC0/AGPL） |
| **`VRM` Blender 5.3 官方扩展** | Blender 5.3 已启用 `vrm` 扩展 | 仅用于导入用户**已有**的 `.vrm` 角色文件（改材质、打光、渲染、转 `3MF`） | 保留骨骼/表情/贴图 |

---

## 2. 标准调用命令

### A. `build123d` 真 `.STEP` 工业内核（`occt_cad_runner.py`）
```powershell
# 先从 scripts/.env_ready.json 读取 paths.occt_python（或跑 python scripts/env_paths.py）
$pyOcct = '<paths.occt_python>'
$occt   = '<SKILL_DIR>/scripts/occt_cad_runner.py'
# 内置 6 大真 NURBS 参数化预设: filleted_enclosure | lofted_duct | swept_handle | revolved_bottle | flanged_bracket | car_body_concept
& $pyOcct $occt --preset filleted_enclosure --params params.json --out-dir out\ --exports step,stl
# 多零件批量模式（1 次 OCCT 冷启动连续生成 N 个零件，省 N-1 次 ~1.5 s 启动开销！）
& $pyOcct $occt --batch jobs.json --out-dir out\ --exports step,stl,3mf
# 或自定义 AI 编写的 build123d 脚本（导出变量 result 或 part）
& $pyOcct $occt --script custom_part.py --out-dir out\ --exports step,stl
```
*(PowerShell 5.1 传 JSON 参数建议走 `.json` 文件路径 `--params params.json`，避免双引号被剥离。)*

### B. `organic_quad_builder.py`（怪兽素体 / 四边面重拓扑 / `MPFB2` 带骨角色）
```powershell
# 从 scripts/.env_ready.json 读取 paths.blender
$bl = '<paths.blender>'
$og = '<SKILL_DIR>/scripts/organic_quad_builder.py'
# 1. 怪兽/人形 100% 四边面底模（preset: humanoid_hero | dragon_wyvern | quadruped_beast | chibi_base，或 --spec 自定义骨骼 JSON）
& $bl --background --factory-startup --python-exit-code 1 --python $og -- --mode creature --preset dragon_wyvern --out out\dragon.glb --target-faces 5000
# 2. 任意脏三角面（Sketchfab / AI Image-to-3D）→ 干净四边面
& $bl --background --factory-startup --python-exit-code 1 --python $og -- --mode remesh --input raw.glb --out out\clean_quad.glb --target-faces 6000
# 3. MPFB2 带骨参数化人体（注意：不加 --factory-startup，否则扩展不加载！）
& $bl --background --python-exit-code 1 --python $og -- --mode mpfb_human --out out\hero.glb --rig default --params mpfb_params.json
```

---

## 3. 能力定位与真实边界（全本地开源）

在 **全本地跨平台（Windows/macOS/Linux + GPU/CPU）** 环境下，坚持 **100% 本地开源、免费、可被 AI 无头调用**，坦诚接受强弱点：
1. **标准机械 / 工业外壳 / 概念曲面** → `unified-cad`（毫秒级布尔/工程图）或 **`occt_cad_runner.py`（真 NURBS / `.STEP`）**。
2. **知名真车 / 文物 / 解剖 / 家具** → **`search_public_assets.py`** → **`ingest_asset.py`**（消毒降面贴地）→ `blender_batch_runner.py`（`art_direction` 一键高级审美 + HDRI）。
3. **写实 / 半写实角色素体** → **`MPFB2`（`--mode mpfb_human --rig default`）** 出带骨干净四边面素体（或若用户**已有**现成 `.vrm` 文件，可经已安装的 `vrm` 扩展直接导入改光/渲染/打印）+ `unified-cad`/`build123d` 做硬表面配件 + Blender 渲染。
4. **有机怪兽 / 概念生物体块** → **`organic_quad_builder.py --mode creature`** 出 100% 纯四边面水密底模（或 `remesh` 清洗现有脏网格）→ `blender_batch_runner.py`（`art_direction: "museum_gallery"`）。
5. **明确边界**：不承诺从零无图直出电影级原创精雕角色或 Class-A 汽车 A 面曲面，也不推荐本地强跑重型 CUDA 3D 扩散大模型。

---

## 4. 关键避坑
- **`cad-occt\.venv` 与主 CAD 环境（`paths.cad_python` / `~/.local/share/modeling-3d-cad/.venv`）严格隔离**，绝不混装破坏依赖。
- **`--mode mpfb_human` 禁止带 `--factory-startup`**（会屏蔽已安装的 `mpfb`/`vrm` 扩展），脚本内部已自动清理默认立方体/灯光/相机。
- **PowerShell 5.1 传 JSON**：一律写入无 BOM `.json` 文件后传路径给 `--params`，不要直接内联 `'{"a":1}'`。
- **`occt_cad_runner.py` 导出**：内置纯 Python 二进制 STL 写入器（绕过 `nanocct 8.0.2.2` `StlAPI_Writer` 返回 `False` 的 Bug）+ 原生 `lib3mf` 毫米 `.3mf` + 中文路径 ASCII 临时中转校验，支持 `--exports step,stl,3mf,brep`。
