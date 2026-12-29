# 三层低 Token 质控防火墙与大项目模块化协议

**目的**：在不烧大模型 Token 的前提下确保小/大项目的几何、格式、视觉与装配质量。用 **0 Token 的纯 Python 确定性校验** 拦截 ~80% 缺陷，用 **1 张拼图 + 独立 `flash` 子智能体** 完成视觉把关（~3k Tokens，主对话永不进多张大图），用 **接口契约 JSON** 把大项目的返工成本锁死在单个失败模块内。

统一解释器（零 GPU 互斥等待、内置 `numpy`，从 `scripts/.env_ready.json` 读取 `paths.cad_python` 或 `paths.blender_python`）：
`$py = "<paths.cad_python>"`（Windows 下也可以用 `"<paths.blender_python>"`）

---

## 第 1 层：确定性自动质检 `qa_gate.py check`（0 Token，~0.2–1 s）

**硬门槛**：任何交付物在进入人工/视觉审查或向用户汇报“完成”之前，必须先跑 `qa_gate.py check` 且返回 **exit `0`**。

```powershell
& $py "<SKILL_DIR>/scripts/qa_gate.py" `
  check <文件或目录...> [--max-tris 100000] [--min-vis-px 1] [--allow-edge-crop] [--require-grounded] [--require-watertight] [--ignore-parts ground,floor]
```

**按格式自动拦截项**：
- **`.pipe`**：UTF-8 BOM（`utf8_bom_detected`）、`bob eval` 报错、非水密部件、`visible_pixels < min_vis_px` 遮挡漏出、主体贴边裁切（可用 `--allow-edge-crop` 降为警告）、可选 `--require-grounded`。
- **`.glb`**：二进制头校验、**材质缺失 `baseColorFactor` 和 `baseColorTexture`**（白模杀手）、未贴图纯白警示、玻璃 `KHR_materials_transmission` 未设 `alphaMode: "BLEND"` 警示、`tris` 预算超限。
- **`.3mf`**：ZIP + XML 校验、**`unit == "millimeter"`**、三角面 `<= 100000`、**尺寸 `< 2.0 mm` 单位漏乘 `×1000` 报错（`2.0–5.0 mm` 警示）**。
- **`.stl` / `.obj`**：二进制/ASCII 面数与包围盒校验；`.stl`（`<= 250k` tris）附加纯 NumPy 水密/非流形/退化面诊断（传 `--require-watertight` 可将漏气标为 error）；OBJ 超 `16 MiB` 提示。
- **`.fbx` / `.mp4` / `.gif`**：文件头与最小有效体积校验；`.mp4` 校验 `ftyp` + `moov` 原子防截断；`.gif` 校验 `GIF87a/89a` 头、结尾 `0x3B` 与帧数 `>= 1`。
- **`.svg` / `.dxf` / `.pdf`**：`.svg` 校验根标签、`viewBox`/正宽高与几何图元数；`.dxf` 校验 `SECTION`/`ENTITIES`/`EOF` 与实体数；`.pdf` 校验 `%PDF-` 头与 `%%EOF` 尾。
- **`.png`**：支持 8-bit & 16-bit PNG，亮度均值/标准差校验，直接拦截全黑（`all_black`）、全白（`all_white`）与纯色空白废图（`flat_blank`）。

---

## 第 2 层：四宫格拼图 + 无上下文单次盲审（仅写实/渲染档，快速/示意档跳过）

**适用**：仅写实/渲染档（L2 / L3）；用户选择“示意清楚/最快”时**直接跳过本层**，仅跑第 1 层 0-Token 校验。
**禁止**：
- 禁止使用 0–10 主观打分制（易导致“玩具级模型越复审分越高”的通胀幻觉）；
- 禁止在同一子智能体里连续多轮复审（消除锚定偏差）；
- 禁止超过 **1 轮** 视觉返工（杜绝 4 轮 Cycles 乒乓空转）。

### 1. 一键拼图（纯 Python + `numpy`，无需 PIL）
```powershell
& $py "<SKILL_DIR>/scripts/qa_gate.py" `
  sheet --inputs hero.png front.png back.png side.png `
  --labels "1:HERO" "2:FRONT" "3:BACK" "4:SIDE" `
  --out contact_sheet.png --size 1024
```
支持 **1–9 张** PNG 自动网格排布（1×1 / 2×1 / 2×2 / 3×2 / 3×3），自动匹配首张输入图长宽比。

### 2. 派发全新无上下文 `flash` 盲审员（客观硬伤二元判定，不打分）
每次必须新开无历史对话的子智能体 `invoke_subagent(TypeName="research", Model="flash", Role="Blind Visual Defect Checker")`：

```text
请用 read_file（MediaResolution="medium"）仅查看这一张拼图：<contact_sheet_abs_path>
目标对象：<简述模型名称与预期核心结构/材质，不要附带任何上一轮修改历史>

只做客观硬伤检查（不要打 0-10 分）：
1. 结构与比例：是否存在明显轮廓失真、穿模、悬空、裁切或用粗陋基础体拼凑冒充复杂雕塑？
2. 材质与通道：是否存在明显缺贴图、纯白模、金属变塑料/水泥感或材质错位？
3. 光影与构图：是否存在过曝、死黑、主体被切边或刺眼地板反光？

严格只回传 <= 5 行纯文字：
第 1 行写 `VERDICT: PASS` 或 `VERDICT: NEEDS_FIX`；
其余行仅在存在硬伤时以 `BLOCKER:` 开头（标明格子编号与具体客观问题，最多 3 条）。不要修改文件，不要回传图片。
```

---

## 第 3 层：大项目模块化接口契约 `assembly_contract.json`

**触发阈值**：`>= 3` 个主要总成、或 `>= 25` 个部件、或英雄角色/多房间场景。

### 工作流
1. **协调者（主会话）只写 1 份 `assembly_contract.json`**：冻结坐标系、单位、每个模块的包围盒包络与三角面预算，以及所有接驳缝隙（`touch` / `clearance` / `overlap`）。
2. **短上下文子智能体并行各建 1 个独立模块**，各自先过第 1 层 `qa_gate.py check`。
3. **运行契约校验**，精确定位哪几个模块越界或浮空：
```powershell
& $py "<SKILL_DIR>/scripts/qa_gate.py" `
  contract --spec assembly_contract.json --base-dir .
```
4. **增量缓存防重跑 `qa_gate.py cache`**：
```powershell
& $py "<SKILL_DIR>/scripts/qa_gate.py" `
  cache --spec assembly_contract.json --base-dir . [--update]
```
先查 `dirty_modules[]` / `clean_modules[]`，**跳过所有未改动模块**；全部校验通过后带 `--update` 刷新 `.build_cache.json`。
5. **局部返工**：只把 `failed_modules[]` 里列出的模块打回重做，其余合格模块不动！
6. **分阶段 `.blend` 缓存**：使用 `scripts/blender_batch_runner.py`（自动维护 `stage1_geom.blend.sha256`）；调光/改材质/换导出格式永不重跑几何生成。

---

## 第 4 扩展工具：`spatial_dfm_audit.py` + `ingest_asset.py` + `qa_gate.py params`

统一使用 `paths.cad_python`（默认 `~/.local/share/modeling-3d-cad/.venv`，含 `trimesh` / `manifold3d` / `fast_simplification` / `numpy`，0 Token）：

1. **空间体检（消除“盲人摸象”）**：
   `python scripts/spatial_dfm_audit.py spatial <mesh...> [--floor-z 0] [--tol 0.005] [--up-z] [--section-out sec_xyz.svg]`
   自动输出 `floating_parts[]`（BFS 支撑连通图）、`penetrating_parts[]`、单位异常警告及 X/Y/Z 中心剖面 SVG。
2. **DFM / FDM 可打印性体检**：
   `python scripts/spatial_dfm_audit.py dfm <mesh> [--unit auto|mm|m] [--overhang-deg 45] [--material PLA|PETG|ABS|ASA|RESIN] [--screw-spec screws.json]`
   检查水密、`>45°` 悬垂面积、桥接跨度、射线壁厚 `min_mm`/`p10_mm`、6 向最佳打印摆放、`screw-spec` 螺丝刀/扳手通道干涉与标准配合公差表。
3. **剪影对齐校验**：
   `python scripts/spatial_dfm_audit.py silhouette --render hero.png --reference ref.png [--min-iou 0.65] [--out diff.png]`
4. **高密度运动扫掠碰撞**（抓中间瞬时擦撞）：
   `python scripts/spatial_dfm_audit.py sweep --spec sweep.json [--steps 120]`
   先 AABB 宽相剔除再 `manifold3d` 精确求交，支持 `static` / `rotate` / `translate_sin`。
5. **跨引擎 GLB 差异体检**：
   `python scripts/spatial_dfm_audit.py parity model.glb`（检查 `BLEND` 排序风险、`transmission`/`clearcoat`/`sheen` 衰减、`doubleSided`、非内嵌 URI、非单位缩放与缺法线）。
6. **外部资产一键消毒降面**：
   `python scripts/ingest_asset.py raw.glb --out-dir clean/ --exports glb,obj,3mf [--target-size-m 1.0] [--max-tris 80000]`
   自动 Y-up→Z-up、`mm↔m` 缩放、去游离微碎片、修法线、`fast_simplification` 减面、XY 居中贴地 `z0=0`、查 `.mtl`/GLB 缺贴图并过 `qa_gate`。
7. **单点参数源影响分析（`qa_gate.py params`）**：
   `qa_gate.py params --spec assembly_contract.json --params params.json [--update]`
   在模块里声明 `"uses_params": ["bolt_d", ...]`，改参数后自动算出 `changed_params[]`、`direct_impacted_modules[]` 与沿 `seams` 传播的 `seam_neighbor_modules[]`。

---

## `assembly_contract.json` 示例
```json
{
  "name": "sample_assembly",
  "units": "m",
  "modules": [
    {
      "id": "base",
      "file": "mod_base.obj",
      "envelope_min": [-0.05, -0.05, 0.0],
      "envelope_max": [0.05, 0.05, 0.10],
      "tol": 0.002,
      "max_tris": 50000
    },
    {
      "id": "top",
      "file": "mod_top.obj",
      "envelope_min": [-0.04, -0.04, 0.10],
      "envelope_max": [0.04, 0.04, 0.20],
      "tol": 0.002,
      "max_tris": 50000
    }
  ],
  "seams": [
    { "a": "base", "b": "top", "axis": "z", "mode": "touch", "expected_gap": 0.0, "tol": 0.002 }
  ]
}
```
支持 `mode`：
- `touch`：`|b_min[axis] - a_max[axis] - expected_gap| <= tol`
- `clearance`：`b_min[axis] - a_max[axis] >= expected_gap - tol`
- `overlap`：三轴最小重叠深度 `>= expected_gap - tol`（适合插销/榫卯）
