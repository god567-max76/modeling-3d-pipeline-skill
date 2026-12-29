---
name: modeling-3d-pipeline
description: Use when the user asks for any 3D model, 3D visualization, concept demo, cutaway or cross-section, exploded view, render, animation, printable part, CAD assembly, STEP solid, game asset, or modification of an existing 3D model with unified-cad (bob/sculta), build123d, or Blender.
---

# 3D Modeling Pipeline（诚实边界 · 真正分工 · 速度硬约束）

## 核心原则（不可违反）

1. **硬读取预算**：触发第 1 步只读 `scripts/.env_ready.json`；提问前最多再读 1–2 份相关 `references/*.md`。**严禁**通读全部文档或读取 `unified_cad_mcp.py` / `bob-live` 源码，也不要叠加第二套确认流程。
2. **三大工具真正分工（禁止 Blender 从零手搓硬表面）**：
   - **建模主力**：规则硬表面、机械结构、家具建筑、习题断面、爆炸图、3D 打印件、工程图、概念白盒 → 一律先走 **`unified-cad`**（毫秒~秒级布尔/阵列/剖面/装配）或 **`build123d`**（精密放样/圆角/真 `.STEP`）。
   - **Blender 定位**：专干**材质、打光、Cycles/Eevee 渲染、H.264 MP4、FBX、中文 3D 立体字、外部网格装配**。需要写实效果图或 PBR GLB 时，把 CAD 或外部底模通过 `inputs[]` 导入 `blender_batch_runner.py` 做 LookDev；**严禁**用 Blender `bmesh` 从零手搓复杂硬表面或雕塑。
3. **代码捏不出雕塑（诚实划出能力边界）**：
   - 带龙吞口/浮雕/雕花的名器（如青龙偃月刀、丈八蛇矛）、写实雕像、角色面部发丝、高细节有机生物，**严禁用 Python `sin/cos`、圆管和球体硬搓冒充写实**。
   - 此类需求必须先按 [asset-sourcing.md](./references/asset-sourcing.md) 检索公开免费底模，或明确告知用户提供外部底模 / AI 3D 生成网格后交由 Blender 清洗与渲染；找不到或用户不提供时，**提前声明代码上限仅为“结构概念版/低模白盒版”**，经用户确认后再做。
4. **速度档位硬约束（绝不违背用户选择的耗时档位）**：
   - **示意清楚 / 最快（目标 ≤ 60 s）**：只走 `unified-cad`（`.pipe` / `cad_build` / `cad_preview`）或单次快速预览；**严禁启动 4 视角 Cycles，严禁多轮视觉 QA 返工**。
   - **按图准 / 打印装配级**：`unified-cad` / `build123d` + `qa_gate.py check` + `spatial_dfm_audit.py`（客观尺寸/水密/干涉/公差），不强跑 Cycles。
   - **写实展示 / 渲染级**：几何定型后进 `blender_batch_runner.py`（`pbr_material_lib.py`，`ao_mode: "tiled"`），先出 1 张主视角确认构图与材质，再按需补多视角与 `glb_live_preview.py --bundle`。

---

## 启动前置检查（零重复探测）

读取 `scripts/.env_ready.json`：
- 存在且 `status` 为 `"ready"` 或 `"partial"` → 直接读取 `paths` 与 `capabilities`，进入 Step 0。
- 缺失或用户要求重装 → 读 [setup-bootstrap.md](./references/setup-bootstrap.md)，运行 `bootstrap_env.py --check` / `--auto`。

按需查阅（**切忌一次全读**）：
- 确认话术/格式菜单/歧义词：[intake-confirmation.md](./references/intake-confirmation.md)
- 公开底模检索矩阵：[asset-sourcing.md](./references/asset-sourcing.md)
- 引擎参数速查与 Bob 语法：[tool-orchestration.md](./references/tool-orchestration.md)
- 质控/DFM/契约协议：[qa-and-modular-protocol.md](./references/qa-and-modular-protocol.md)
- 审美色板 / `build123d` / 踩坑：[art-direction.md](./references/art-direction.md) · [complete-engines.md](./references/complete-engines.md) · [tool-pitfalls-and-recipes.md](./references/tool-pitfalls-and-recipes.md)

---

## Step 0 — 10 秒能力边界分流

| 档位 | 典型需求 | 立即动作 |
| :-: | :--- | :--- |
| **🟢 直接可做（参数化/硬表面）** | 机械/传动/工程图、`.STEP` 外壳/风道/支架、习题断面/晶体/爆炸图、3D 打印件、家具/户型白盒、硬表面产品展示、简单几何兵器（结构示意）、中文 3D Logo、MP4、`MPFB2` 基础素体 | 进 Step 1（仅问缺失项） |
| **🟡 需外部底模 / 搜库或降级确认** | **带浮雕/龙纹/雕塑细节的名器（如青龙偃月刀、丈八蛇矛）**、指定现实工业品（保时捷 911 等）、写实雕像/动物/植物/软装/文物扫描/解剖 | 先告知代码建模边界，按 [asset-sourcing.md](./references/asset-sourcing.md) 搜公开底模或询问用户是否提供外部底模/AI 3D 网格，或降级为结构概念版 |
| **🟠 缺关键条件** | 缺尺寸、参考图、打印机/材料、公差或交付格式 | 列清 2–3 项缺失输入，合并进 Step 1 问清 |
| **🔴 超出本地范围** | 原创电影级/二次元精雕面部发丝、表情表演、Class-A 汽车 A 面、重流体/布料/破碎仿真、FEA/CFD、原生 `.step` 特征树逆向 | 首句直说原因并给 2–3 务实替代，不硬承诺 |

---

## Step 1 — 极简按缺确认（1 轮 ≤ 4 题）

已明确项绝不重问，只问缺失槽位（首项 `(推荐)`，标明耗时与打开方式，留“我不确定，帮我推荐”）：
- 缺用途：看懂题目 / 展示好看 / 查尺寸 / 3D 打印 / 游戏网页
- 缺格式：从 [intake-confirmation.md](./references/intake-confirmation.md) 选 6–8 项
- 缺精细度（**直接锁定执行引擎与耗时**）：示意清楚（最快 ≤ 60 s）/ 按图准 / 打印装配级 / 写实渲染级
- 缺风格/约束：展示类给 6 套 `art_direction`（`apple_minimal` / `luxury_dark` / `muji_warm` / `editorial_diagram` / `cyber_editorial` / `museum_gallery`）

三要素齐全或明说“直接做”→ 一行确认直出；修改已有模型 → 原地迭代不重问用途。

---

## Step 2 — 按档位直出执行

### 路径 A：规则硬表面 / 机械 / 概念示意 / 打印 / 工程图（默认主力）
- **`unified-cad` MCP**：`cad_build`（`.pipe` / `gen_asset.py` / 原生 `manifold3d`）、`cad_audit`（任意路径修复/干涉/3MF）、`cad_drawing`（SVG/DXF/A3 PDF）、`cad_motion`（运动学）、`cad_preview`（`.pipe` 概念预览）。
- **`build123d` OCCT**：`<paths.occt_python> scripts/occt_cad_runner.py --preset ... --exports step,stl,3mf`。
- 若用户选了**“示意清楚 / 最快”**：出完 CAD 预览/PNG/GLB 并跑完 0-Token `qa_gate.py check` 后**直接交付**。

### 路径 B：写实展示 / PBR 渲染 / MP4 / FBX / 中文立体字（Blender LookDev）
1. **先备几何（不手搓）**：硬表面优先用路径 A 导出 `.glb`/`.obj` 放进 `job.json` 的 `inputs[]`；雕塑/实物用 `ingest_asset.py` 清洗外部底模后导入。`blender_script` 仅用于轻量装配、展台（`blender_geom_kit.py` 通用工具）或程序化补充，严禁手搓雕塑。
2. **单进程 LookDev + 渲染 + 导出**：
   - 材质优先用 `pbr_material_lib.py`（12 套无烘焙无缝贴图，`exports.glb.ao_mode: "tiled"`）。
   - 命令：`<paths.blender> --background --factory-startup --python-exit-code 1 --python <SKILL_DIR>/scripts/blender_batch_runner.py -- --config job.json`
   - 离线单文件 3D 预览（双击即开，无需后台服务）：在 `job.json` 的 `exports` 中加 `"html": {"out": "preview.html"}`，或运行 `glb_live_preview.py model.glb --bundle preview.html --no-open --json`。仅手机局域网扫码时才启 `--lan`。

---

## Step 3 — 客观质控（废除 10 分制与多轮乒乓）

1. **所有档位必跑（0 Token，~1 s）**：`<paths.cad_python> <SKILL_DIR>/scripts/qa_gate.py check <产出文件...>`（装配/打印件补跑 `spatial_dfm_audit.py`），确认水密、包围盒、无穿模/浮空、无缺材质/空白图。
2. **仅写实/渲染档追加 1 次盲审（快速/示意档跳过）**：
   - 用 `qa_gate.py sheet` 拼图后，派发 **1 次全新无历史上下文**的 `flash` 子智能体盲审，**严禁打 0–10 分，严禁在同一子智能体连续复审**。
   - 只判 `VERDICT: PASS | NEEDS_FIX` 并列举客观硬伤（明显比例崩坏、穿模/浮空、曝光死黑/过曝、塑料感失真）。
   - 发现 `BLOCKER` **最多原地修 1 轮**即交付；若触及代码几何上限，如实说明局限，不假装高分通过。

---

## Step 4 — 交付与红线

仅交付用户选中的格式 + 大白话打开方式与真实可点链接。

| 错误做法（禁止） | 正确做法 |
| :--- | :--- |
| 展示/硬表面任务踢掉 `unified-cad`/`build123d`，用 Blender `bmesh` 从头手搓 | CAD 引擎出几何，`inputs[]` 进 Blender 专做材质/灯光/渲染 |
| 用 Python 圆管/球体硬搓龙吞口、浮雕、写实雕塑 | 走 🟡 档：搜底模 / 外部网格导入 / 明确降级为结构概念版 |
| 用户选“最快/示意清楚”，却强跑 4 视角 Cycles 与多轮返工 | 严格按 Q3 速度档位走 `unified-cad`，60 秒内直出 |
| 同一子智能体连续复审打 0–10 分，把玩具级模型评成 `8.5 PASS` | 废除打分制；0-Token 客观体检 + 最多 1 次无上下文盲审，最多修 1 轮 |
