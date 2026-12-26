# 首次环境自检与自动安装协议（零日常 Token 开销）

> **设计目标**：让从 GitHub 刚下载本 Skill 的用户**一次全自动装好全部开源依赖**；同时让老用户在第 2 次、第 N 次调用时**彻底跳过冗长环境探测（0 命令行探测、仅 1 次 ~7 ms JSON 读取）**。

---

## 1. 一次落盘印章机制（`scripts/.env_ready.json`）

1. **每次触发 `modeling-3d-pipeline` 的第一步**，先用 `read_file` 查看 `scripts/.env_ready.json`：
   - **存在且 `status` 为 `"ready"` 或 `"partial"`**：直接读取其中记录的 `paths`（`cad_python`、`occt_python`、`blender`、`bob`、`cjk_font`）与 `capabilities` 开关，**立即跳过所有安装与环境探测，直接进入 Step 0！**
   - **文件不存在（首次克隆/下载）或用户要求重新配置**：才执行下面的自动安装流程。
2. **仅当本机发生路径变化（如新装了 Blender 或删除虚拟环境）时**，跑一次 `python scripts/bootstrap_env.py --recheck` 刷新印章即可。

---

## 2. 首次自动准备流程（仅在 `.env_ready.json` 缺失时跑一次）

1. **先做快速只读探测**（若系统 PATH 无全局 `python`，可用 `py -3`、`python3` 或 `uv run --python 3.12 python`）：
   ```bash
   python scripts/bootstrap_env.py --check
   ```
2. **向用户确认安装动作（如有缺失软件/大容量下载）**：
   - 自动创建隔离 Python 虚拟环境（`~/.local/share/modeling-3d-cad/.venv` + `~/.local/share/cad-occt/.venv`）安装开源库（`numpy` / `manifold3d` / `trimesh` / `fast-simplification` / `ezdxf` / `Pillow` / `mcp` / `build123d`）；
   - 如本机已装 Blender 4.2+/5.x，经官方扩展 CLI 安装免费开源扩展 `mpfb` 与 `vrm`；
   - 如本机未装 Blender，**先询问用户是否允许调用包管理器（Windows `winget` / macOS `brew`）自动下载安装 Blender，或给官方下载地址**（不擅自静默下几百 MB 大安装包）。
3. **一键自动补齐并生成印章**：
   ```bash
   python scripts/bootstrap_env.py --auto [--install-blender] [--skip-occt] [--mirror https://pypi.tuna.tsinghua.edu.cn/simple]
   ```
   完成后自动写入 `scripts/.env_ready.json`（已被 `.gitignore` 忽略，不污染 Git）。

---

## 3. 可选：`unified-cad` MCP 挂载（随仓库自带，零强依赖）

仓库 `mcp/unified_cad_mcp.py` 可直接在独立 `cad-venv` 中运行（`mcp/mcp_config.example.json` 为配置示例）。即使未额外安装 `sculta-rattle` 或 `bob`，内置的 `manifold3d` + `trimesh` + `ezdxf` + `fast_simplification` 仍可直接驱动 `cad_build`、`cad_audit`、`cad_drawing`（SVG/DXF 剖面）与 `qa_gate`；若本机另有 `bob` 或 `sculta-rattle`（由 `MODELING_BOB_BIN` / `SCULTA_TOOLS_DIR` 环境变量指定），则自动无缝解锁附加功能。
