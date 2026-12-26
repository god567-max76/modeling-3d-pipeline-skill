# modeling-3d-pipeline-skill

**100% 本地开源 · 跨平台 GPU/CPU · 零重复探测 · 低 Token 质控的 AI 3D 建模与工业 CAD Skill。**

将精确参数化几何（`manifold3d` / `build123d` OCCT `.STEP` / 可选 `bob` DSL）、公开 CC0 资产多源检索、DFM/FDM 空间体检、与无头 Blender PBR 写实渲染/烘焙（GLB / 3MF / STL / STEP / DXF / SVG / FBX / MP4）整合进统一工作流——零付费云端调用、零 CUDA 强绑定。

---

## 核心特性

1. **零重复探测 · 一次落盘印章（`scripts/.env_ready.json`）**
   - **首次下载后**：AI 仅需跑一次 `bootstrap_env.py --check` / `--auto`，自动在隔离虚拟环境中安装开源依赖（`numpy` / `trimesh` / `manifold3d` / `fast-simplification` / `ezdxf` / `Pillow` / `mcp` / 可选 `build123d` 与 Blender `mpfb`/`vrm` 扩展），并在本机生成 `scripts/.env_ready.json`（已 `.gitignore`）。
   - **第 2 次及以后每次调用**：AI 先用 ~7 ms 读取 `scripts/.env_ready.json` 即可获取本机路径与能力开关，**彻底跳过环境探测与依赖检查，节省日常对话上下文与 Token**。
2. **明确能力边界分流 + 极简按缺确认**
   - 先过 10 秒边界分流（直接可做 / 需先搜公开库 / 缺关键参数 / 超出本地范围不硬承诺），不“许愿式建模”，只针对缺失项发起 1 轮极简选择。
3. **三层低 Token 质控防火墙（`scripts/qa_gate.py` + `scripts/spatial_dfm_audit.py`）**
   - **0-Token 确定性校验**：水密性、非流形边、3MF 毫米单位校验、GLB 贴图/颜色完整性、`>45°` 悬垂/壁厚/螺丝刀通道 DFM、高密度运动干涉扫掠（120 步）。
   - **1 张四宫格拼图 + 独立 `flash` 视觉审查**：主对话不再逐张读入大图，显著降低长会话开销。
   - **大项目模块化契约（`contract` / `cache` / `params`）**：接口越界精准打回单个失败模块。
4. **6 套小白免调参高级审美（`art_direction`）+ 一键批处理（`scripts/blender_batch_runner.py`）**
   - `apple_minimal` / `luxury_dark` / `muji_warm` / `editorial_diagram` / `cyber_editorial` / `museum_gallery`，配合自动跨平台 GPU 选择（`OPTIX -> CUDA -> HIP -> METAL -> ONEAPI -> CPU`）与中文字体自动检测。
5. **自带可移植 `unified-cad` MCP 服务（`mcp/unified_cad_mcp.py`）**
   - 提供 `cad_build` / `cad_audit` / `cad_drawing` / `cad_motion` / `cad_preview` 5 个高频工具；即使本机未额外安装 `bob` 或 `sculta-rattle`，内置纯 Python/`manifold3d`/`trimesh`/`ezdxf` 兜底引擎仍可直接输出并审计 `3MF` / `STL` / `OBJ` / `GLB` / `SVG` / `DXF` 与装配干涉报告。

---

## 快速安装与使用

### 1. 放入 Agent 的全局或项目 Skills 目录

例如：
```bash
git clone https://github.com/god567-max76/modeling-3d-pipeline-skill.git ~/.gemini/config/skills/modeling-3d-pipeline
```
*(Windows PowerShell 可将目标放在 `$env:USERPROFILE\.gemini\config\skills\modeling-3d-pipeline`)*

### 2. 首次环境检查与一键安装（仅需运行 1 次）

```bash
cd ~/.gemini/config/skills/modeling-3d-pipeline

# 1) 只读检查本机已有软件（Python / OCCT / Blender / GPU / CJK 字体）
python scripts/bootstrap_env.py --check

# 2) 一键安装缺失的隔离 venv 包并写入 scripts/.env_ready.json 印章
python scripts/bootstrap_env.py --auto

# 可选参数：
#   --mirror https://pypi.tuna.tsinghua.edu.cn/simple   # 国内 PyPI 镜像加速
#   --skip-occt                                          # 跳过 ~180 MB build123d (.STEP 内核)
#   --install-blender                                    # 本机未装 Blender 时尝试通过 winget / brew 安装
#   --recheck                                            # 以后新增/移动 Blender 后刷新 .env_ready.json
```

### 3. （可选）挂载 `unified-cad` MCP 服务

将 `scripts/.env_ready.json` 中的 `paths.cad_python` 填入客户端 MCP 配置（参考 [mcp/mcp_config.example.json](./mcp/mcp_config.example.json)）：

```json
{
  "mcpServers": {
    "unified-cad": {
      "command": "<paths.cad_python>",
      "args": ["<SKILL_DIR>/mcp/unified_cad_mcp.py"],
      "env": { "PYTHONUTF8": "1" }
    }
  }
}
```

### 4. 运行离线自检测试

```bash
python tests/smoke_test.py
```

---

## 目录结构

```text
modeling-3d-pipeline/
├── SKILL.md                        # 主技能规范与极速分流入口
├── README.md
├── LICENSE                         # GNU GPL v3.0
├── mcp/
│   ├── unified_cad_mcp.py          # 可移植 5 合 1 CAD MCP（含纯 Python 3MF/SVG/DXF/干涉兜底）
│   └── mcp_config.example.json     # MCP 客户端配置示例
├── references/
│   ├── setup-bootstrap.md          # 首次自检与零重复探测协议
│   ├── intake-confirmation.md      # 能力边界分流、确认话术与 10 项交付格式菜单
│   ├── asset-sourcing.md           # CC0 / 公开资源 3 层高召回检索规范
│   ├── task-taxonomy.md            # 24 类用途 × 领域工具推荐排序
│   ├── tool-orchestration.md       # 小/中/大规格路径与参数速查
│   ├── art-direction.md            # 6 套高级审美配方与色板
│   ├── complete-engines.md         # build123d (.STEP) / 四边面有机底模 / MPFB2
│   ├── qa-and-modular-protocol.md  # 三层质控、DFM 体检与契约缓存
│   ├── production-pipeline.md      # L2/L3 生产级 Iron Laws
│   ├── domain-playbooks.md         # 6 大实测工程量化基准
│   └── tool-pitfalls-and-recipes.md# 常见几何、GLB 烘焙与 Blender API 避坑
├── scripts/
│   ├── env_paths.py                # 跨平台路径解析器（ENV -> .env_ready.json -> OS 默认）
│   ├── bootstrap_env.py            # 一次性依赖安装 + .env_ready.json 缓存生成器
│   ├── qa_gate.py                  # 0-Token 多格式校验 / 四宫格拼图 / 模块契约与缓存
│   ├── spatial_dfm_audit.py        # 空间连通性 / 45° 悬垂与壁厚 DFM / 120 步运动干涉
│   ├── ingest_asset.py             # 外部资产消毒、贴地、缩放归一化与预算减面
│   ├── search_public_assets.py     # Poly Haven / Sketchfab / Printables / ambientCG / Smithsonian / GitHub 并发检索
│   ├── occt_cad_runner.py          # build123d 真 NURBS / .STEP / STL / 3MF 运行器
│   ├── blender_hip_render_kit.py   # 跨平台 Cycles GPU 自选 + AgX/OIDN + 8 角点自动构图
│   ├── blender_batch_runner.py     # 单进程批量材质/HDRI/中文 3D 字/渲染/GLB/FBX/MP4
│   ├── blender_pbr_bake_glb.py     # S1a / S1b / S2 图集烘焙与零漏色验证
│   ├── organic_quad_builder.py     # 100% 纯四边面怪兽/人形/重拓扑/MPFB2 骨骼人体
│   └── gen_asset.py                # 8 类常用高频参数化模板
└── tests/
    └── smoke_test.py               # 离线可移植自检（语法/隔离空环境/QA/3MF/STL/MCP）
```

---

## 能力定位与坦诚边界

- **擅长**：标准机械与 CNC `.STEP`、3D 打印实用件与 DFM 公差核验、工业外壳与结构装配、习题截面/晶体/爆炸演示、直线家具/户型白盒、多材质产品光影与 6 套高级审美渲染、公开真车/文物检索翻新、四边面生物素体与 `MPFB2` 带骨人体素体。
- **不硬承诺**：零参考图从零直出电影级原创写实/二次元角色精雕、表情绑骨表演、Class-A 汽车 A 面自由曲面、物理流体/布料/破碎及 FEA/CFD 仿真（会直说原因并给出搜索底模或专业软件替代方案）。

---

## 开源协议与致谢

- 协议：**[GNU GPL v3.0](./LICENSE)**（与随附 `mcp/unified_cad_mcp.py` 及上游 CAD 模块兼容）。
- 依赖与支持项目：[Blender](https://www.blender.org/)、[build123d / OpenCASCADE](https://github.com/gumyr/build123d)、[manifold3d](https://github.com/elalish/manifold)、[trimesh](https://github.com/mikedh/trimesh)、[fast-simplification](https://github.com/pyvista/fast-simplification)、[ezdxf](https://github.com/mozman/ezdxf)、[Pillow](https://python-pillow.org/)、[MPFB2 / MakeHuman](https://static.makehumancommunity.org/mpfb.html)；并支持对接 [Poly Haven](https://polyhaven.com/)、[ambientCG](https://ambientcg.com/)、[Smithsonian Open Access 3D](https://3d.si.edu/) 等公开开源资源库。

---

### English Summary

**modeling-3d-pipeline-skill** is a 100% local, open-source 3D CAD, DFM printability, public CC0 asset retrieval, and headless Blender PBR rendering skill for AI agents.

- **One-shot bootstrap (`scripts/bootstrap_env.py --auto`)**: Installs isolated `.venv` dependencies (`manifold3d`, `trimesh`, `fast-simplification`, `ezdxf`, `Pillow`, `mcp`, optional `build123d` for `.STEP`, and Blender `mpfb`/`vrm` extensions) and caches local capabilities into gitignored `scripts/.env_ready.json`.
- **Zero-token repeat checks**: Subsequent runs read `scripts/.env_ready.json` once (~7 ms) without re-probing the system.
- **Portable `unified-cad` MCP (`mcp/unified_cad_mcp.py`)**: Works out-of-the-box with built-in pure-Python `3MF`/`SVG`/`DXF`/boolean collision fallbacks, while unlocking extra generators if optional `bob` / `sculta-rattle` are configured.
