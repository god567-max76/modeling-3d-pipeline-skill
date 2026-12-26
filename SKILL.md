---
name: modeling-3d-pipeline
description: Use when the user asks for any 3D model, 3D visualization, concept demo, cutaway or cross-section, exploded view, render, animation, printable part, CAD assembly, STEP solid, game asset, or modification of an existing 3D model with unified-cad (bob/sculta), build123d, or Blender.
---

# 3D Modeling Pipeline（全本地开源 · 能力分流 · 极速质控）

## 核心原则

1. **先判能力边界，再判用途（拿来干什么），最后选最轻够用的开源工具**。
2. **绝不预设默认交付格式**，也绝不硬承诺超出能力范围的活；只追问缺失的关键参数，减少无效沟通。
3. **不默认从零硬建**：指定真实对象、复杂写实软装/文物/解剖，先搜公开免费/CC0/需登录资源。

---

## 启动前置检查（0 重复探测 · 一次落盘印章）

触发本 Skill 的**第一个动作**是用 `read_file` 查看 `scripts/.env_ready.json`：
- **文件存在且 `status` 为 `"ready"` 或 `"partial"`**：直接读取其中的 `paths` 与 `capabilities`，**跳过所有安装与环境探测**，立即进入 Step 0（不额外跑检查命令、不消耗探测 Token）。
- **文件不存在（首次从 GitHub 下载）或用户要求重装**：加载 [setup-bootstrap.md](./references/setup-bootstrap.md)，运行 `python scripts/bootstrap_env.py --check` 检查缺失项，确认重资产下载（如未装 Blender / ~180 MB `build123d`）后执行 `python scripts/bootstrap_env.py --auto` 自动安装并生成 `.env_ready.json` 印章。

按需加载参考文档：
- **首次环境自检 / 一键安装协议（零重复探测）**：[setup-bootstrap.md](./references/setup-bootstrap.md)
- 能力分流卡、最小输入清单、确认话术、格式菜单、歧义词表：[intake-confirmation.md](./references/intake-confirmation.md)
- 公开资源检索闸门、多源库矩阵、3 层召回协议：[asset-sourcing.md](./references/asset-sourcing.md)
- 24 类用途 × 领域推荐排序表：[task-taxonomy.md](./references/task-taxonomy.md)
- 工具分工、小/中/大极速路径与 Bob 速查卡：[tool-orchestration.md](./references/tool-orchestration.md)
- 一键高级审美（6 套小白免调参摄影配方 + 色板）：[art-direction.md](./references/art-direction.md)
- 开源扩展引擎（`build123d` `.STEP` / `organic_quad_builder.py` / `MPFB2`）：[complete-engines.md](./references/complete-engines.md)
- 三层低 Token 质控、空间/DFM/扫掠/跨引擎体检与参数依赖：[qa-and-modular-protocol.md](./references/qa-and-modular-protocol.md)
- L2/L3 生产级 Iron Laws 与 4-Stage Contract：[production-pipeline.md](./references/production-pipeline.md)
- 量化实测基准：[domain-playbooks.md](./references/domain-playbooks.md)
- 工具踩坑与配方：[tool-pitfalls-and-recipes.md](./references/tool-pitfalls-and-recipes.md)

---

## Step 0 — 10 秒能力边界分流（先于一切提问与工具调用）

收到需求先用 ≤10 s 归入 1 档，**越界直接坦白，不空转追问**：

| 档位 | 典型需求 | 立即动作 |
| :-: | :--- | :--- |
| **🟢 直接可做** | 标准机械/传动/工程图、圆角外壳/风道/支架/瓶体 `.STEP`、习题断面/晶体/爆炸演示、3D 打印实用件（带 DFM）、直线家具/户型白盒、硬表面 CMF/中文 Logo/MP4/GLB、四边面怪兽素体/`MPFB2` 带骨人体素体 | 进入 Step 1（仅问缺失项） |
| **🟡 需先搜公开库** | 指定真实工业品（如保时捷 911）、写实软装/道具、文物扫描/化石/航天器/人体解剖 | 先过 **Step 1.5** 检索，带着“找到 / 需登录 / 未找到”再向用户确认 |
| **🟠 缺关键条件** | 缺尺寸、多角度参考图、打印机类型、公差、是否商用、交付格式或目标平台 | **直接列出缺失的 2–3 项具体输入** + 默认限制，合并进 Step 1 一轮问清 |
| **🔴 超出本地范围** | 原创电影级/二次元精雕面部发丝、表情绑骨表演、Class-A 汽车 A 面曲面、布料/毛发/流体/破碎、FEA/CFD 物理仿真、原生 `.step` 特征树逆向修改 | **第一句话直说做不了与原因**，给 2–3 务实替代（简化概念体块 / 改用专业软件 / 搜现成免费底模），**不硬承诺、不展开多轮无效提问** |

---

## Step 1 — 极简按缺确认（Intake Gate，1 轮 ≤ 4 题）

- **已明确项绝不重问**！仅针对缺失项发起 **1 次 `ask_question`**（大白话、无术语、标明例子+耗时/打开方式，首项 `(推荐)`，留“我不确定，帮我推荐”）：
  - 缺失用途 → Q1：拿来做什么？（看懂题目 / 展示好看 / 查尺寸 / 打印 / 游戏网页）
  - 缺失格式 → Q2：要哪些成品？（从 [intake-confirmation.md](./references/intake-confirmation.md) 10 项菜单挑 6–8 项）
  - 缺失精细度 → Q3：做多细？（示意清楚 / 按图准 / 打印装配级 / 旗舰写实）
  - 缺失风格或约束 → Q4：展示类优先直接给 **6 套 `art_direction` 风格**（苹果极简白棚 / 黑金暗调 / 原木奶油 / 期刊说明 / 冷调青橙科幻 / 博物馆聚光）；工程/打印/游戏类按 [intake-confirmation.md](./references/intake-confirmation.md) 抽最关键 1 题（如参考图/尺寸/打印机/目标平台）。
- **防“许愿式建模”**：宏大模糊需求把面数、贴图/材质/动画/可编辑工程文件、参考资料与可接受简化程度折叠进 Q2–Q4，未明确前绝不开工。
- **例外**：① 三要素齐全或明说“直接做”→ 一行确认直出；② **修改已有模型** → 不重问用途，原地改副本出图（仅在格式不明时补问 1 题）。
- **扫歧义词**：“可拆”（演示剖切 vs 实物拼装）、“精致”（配色清晰 vs 写实光影）、“按尺寸”（比例对 vs 公差级）、“模型”（可视化 vs 实体）、“测试一下你”（绝不默认做满）。

---

## Step 1.5 — 公开资源检索闸门（仅 🟡 档触发）

完整矩阵与模板见 [asset-sourcing.md](./references/asset-sourcing.md)。
- **默认策略**：优先 **CC0 / 免费免登录**；**免费但需登录**也可采纳（给直达 URL 与手动下载提示，严禁绕过登录/CAPTCHA/付费墙）；付费与 NC 仅提示不默认采纳；严禁调用付费云工具（`render_cloud`/`generate_3d`/`generate_image`/`generate_video`）。
- **3 层高召回**：先跑 `scripts/search_public_assets.py "<英文主词>" --alt "<同义/代号>"`（并发查 Poly Haven / Sketchfab / Printables / ambientCG / Smithsonian 3D / GitHub 6 大公开 API）+（Blender MCP 在线时）`search_assets` → 放宽同义词/车型代号 → 跨格式借道（`STEP/STL ↔ Blender`、`GLB ↔ cad_audit`）+ 兜底 `search_web`。
- **准入审查**：记入 `assets_external/SOURCES.md`；查面数（16 GB RAM 单件 `<= 300k–500k` tris），用 `scripts/ingest_asset.py` 消毒/摆正/贴地/减面并过 `qa_gate.py check`。
- **未找到**：严禁猜测外形或硬承诺，直接给 4 选 1（近似模型 / 基于参考图重建 / 降精度概念版 / 等补资料）。

---

## Step 2 — 隐式级别、开源工具总表与全规格极速路径

| 级别 | 用户选择 | 主力工具链 | 验证门槛 |
| :-: | :--- | :--- | :--- |
| **L0** | 草图/占位 | `cad_build(preview=true)` | `ok: true` |
| **L1** | 看懂结构/比例 | `unified-cad`（`cad_build`/`cad_preview`/`cad_motion`） | `qa_gate` + `--visibility`（2-Shot，960×720 @ spp=16–24） |
| **L2** | 好看/展示/MP4/Logo | `unified-cad` / `build123d` → **`blender_batch_runner.py`**（`art_direction`） | `qa_gate check` + `sheet` + `flash` 文字审查 |
| **L3** | 打印装配/CNC/`.STEP`/引擎资产 | `unified-cad` / **`occt_cad_runner.py`** +（按需）`Blender` | `qa_gate check` + `cad_audit` / `dfm` + `sheet` `flash`（大项目加 `contract`/`cache`/`params`） |

### 核心本地开源工具（零付费、零 CUDA）
| 工具 | 定位与实测速度 |
| :--- | :--- |
| **`unified-cad` MCP（默认主力）** | 5 合 1：`cad_build`（`.pipe` / `gen_asset` 8 类 / 原生 `manifold3d`，阶跃轴 ~0.6 s、齿轮 ~0.05 s）、`cad_audit`（任意路径修复/干涉/GLB Z-up）、`cad_drawing`（SVG/DXF/A3 PDF）、`cad_motion`（运动学 CSV）、`cad_preview`（网页/手机 3D 链接） |
| **`build123d`（`scripts/occt_cad_runner.py`）** | 隔离 `.venv`（`paths.occt_python`）真 B-Rep/NURBS：圆角壳、放样风道、扫掠手柄、旋压瓶、加强筋支架、概念轿跑及自定义 `.py`，导出 `.step`/`.stl`/`.3mf`/`.brep`（`0.17–0.72 s`） |
| **`Blender 4.2+/5.x`（`scripts/blender_batch_runner.py`）** | 单次 GPU 进程（OPTIX/CUDA/HIP/Metal/CPU 回退）完成导入/焊接/跨平台中文 3D 字/6 套 `art_direction`/`realism`/CC0 HDRI/`six_view`/GLB/FBX/MP4 |
| **`scripts/organic_quad_builder.py`** | 4 预设怪兽/人形 100% 纯四边面（`0.9–1.9 s`）、任意脏网格 `remesh` 四边面、`MPFB2` 带骨人体素体（`0.61 s`，禁加 `--factory-startup`） |
| **质控与检索脚本** | `search_public_assets.py`（6 源并发）、`ingest_asset.py`（消毒减面贴地，~80 ms）、`spatial_dfm_audit.py`（`spatial`/`dfm`/`silhouette`/`sweep`/`parity`）、`qa_gate.py`（`check`/`sheet`/`contract`/`cache`/`params`） |

### 全规格省时/省 Token 策略
- **小任务（L0/L1）**：优先 `cad_preview(path=..., script=...)` 或 `cad_build(archetype=...)` 1–2 轮直出；主对话 `> 80k` token 委派短上下文 `flash` 子智能体。
- **中任务（L2）**：1 份 `job.json` 交给 `blender_batch_runner.py`（复用 `stage1_geom.blend` 缓存，禁多次冷启动）。
- **大任务（L3 ≥3 总成 / ≥25 部件）**：冻结 `params.json` + `assembly_contract.json`，并行子智能体分建模块，用 `qa_gate.py params` + `cache` + `contract` 只返工受影响模块，重 Blender 任务走 `_run_blender.ps1` 互斥锁。
- **视觉质检铁律**：先 0-Token `qa_gate.py check` → 再拼 1 张 `sheet`（1–9 格）交短上下文 `flash` 子智能体只返 ≤5 行文字，**主对话不进多张大图**。

---

## Step 3 — 交付与 Red Flags

**严格只交付用户选中的格式**，每份附大白话说明（是什么 + 怎么打开 + 用途）；勾选“在线 3D 预览链接”**必须**真实调用 `cad_preview`（手机 `lan=true`）返回可点链接，严禁让小白自己敲命令。末尾轻问是否微调或补充其他格式。

| 错误念头 | 正确动作 |
| :--- | :--- |
| 没判能力边界就答应“精致原创角色/A 面超跑/流体仿真” | 先过 Step 0！直说边界并给务实替代，零空转追问 |
| 看到图纸/“可拆”就默认打印+3MF；或没问格式就塞全套 | 用途优先，只按缺失项问 1 轮，只交选中格式 |
| 知名真车/复杂文物直接从零拼几何 | 先过 Step 1.5 三层检索，找到用 `ingest_asset.py`，找不到给 4 选 1 |
| 把 `bob` 网格导 GLB 开 Blender 焊接再拷进 `sculta-models\` | 直接 `cad_build` / `cad_audit` 任意路径进程内完成 |
| `bob text3d` 输中文 / `--variant` 混用 `--render` / `//` 注释 / BOM | 中文走 Blender；`--variant` 配 `--out-dir --ext`；只用 `#`；写无 BOM UTF-8 |
| Blender 5.3 直接设 `file_format='FFMPEG'` / 导动画 GLB 漏 `--scene` | 先设 `media_type='VIDEO'`；GLB 动画必带 `--scene` |
| 主对话连读多张大图 QA / 中大任务开 4–6 次冷启动 | 用 `qa_gate.py sheet` + `flash`；合并 1 份 `job.json` 单进程跑完 |
