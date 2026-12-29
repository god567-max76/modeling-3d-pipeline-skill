# 公开资源检索与复用闸门（Step 1.5 Asset Sourcing Gate）

> **核心理念**：不要默认所有资产都从零手写建模。对指定真实对象、大型/复杂场景、有机主体或真实内部结构数据，**先搜公开免费资源，再决定直接复用、二次改造还是降级自建**。

---

## 1. 触发门槛（何时搜 vs 何时不搜）

| 场景类型 | 动作 | 原因 |
| :--- | :--- | :--- |
| **习题/定制尺寸工程件、标准齿轮/轴/法兰、简单支架/外壳、8 类 `gen_asset` 原型、概念几何/白盒、纯几何结构示意兵器（无浮雕/雕塑）** | **跳过搜索，直接 `unified-cad` / `build123d` 参数化建模** | 参数化引擎更快更准可控，无需搜网 |
| **写实冷兵器 / 带龙吞口、浮雕、雕花的名器（如青龙偃月刀、丈八蛇矛）** | **必先搜索底模，或提示外部底模 / AI 3D 网格** | 代码捏不出写实雕塑与浮雕；找不到时必须诚实降级为结构概念版，严禁代码圆管冒充写实 |
| **指定真实工业品/具体现代型号**（如“保时捷 911”、具体相机/家电/地标/特定动漫 IP） | **必先搜索** | 从零手搓外形易失真且极耗时 |
| **大型/复杂场景、写实家具道具、角色/动物/植物/雕像** | **必先搜索** | Poly Haven / Sketchfab / Quaternius 等成品远高于脚本几何 |
| **真实内部结构或科学/地理数据**（人体解剖、发动机总成、航天器、文物扫描、分子、城市/地形） | **必先搜索** | 依靠真实 CAD / 扫描 / 数据库才准确 |
| **用户说“参考网上的/用现成的/别从头做”** | **必先搜索** | 直接响应意图 |

---

## 2. 默认许可与访问策略

| 资源层级 | 是否默认采纳 | 说明 |
| :--- | :---: | :--- |
| **1. CC0 / Public Domain（免登录直下）** | **最优先** | 无版权限制，商用/个人/开源均可，无需署名 |
| **2. 免费开源 / 免登录社区资源**（如 GitHub MIT/Apache、Printables、NASA、Smithsonian） | **优先** | 核对具体仓库/页面许可标签（CC-BY 需标注署名） |
| **3. 免费但需登录账号下载**（如 Sketchfab 免费下载、GrabCAD、Fab Free、MakerWorld、TraceParts、McMaster） | **允许采纳** | 列出直达链接 + 许可 + “需免费登录后手动下载放入 `<项目>/assets_external/`”提示 |
| **4. CC-BY-NC / ND（非商用/禁改）** | **仅提示，不默认商用** | 若用户仅用于学习/演示且明确确认可用，否则优先选可商用替代 |
| **5. 付费模型 / 需付费订阅 / 带反爬或验证码拦截** | **不默认采纳、不绕过** | 如实告知付费或受限；严禁绕过登录墙/CAPTCHA/付费墙；严禁擅自调用付费云端生成工具（`render_cloud`/`generate_3d`/`generate_image`/`generate_video`） |

---

## 3. 双通道高召回搜索引擎（防“什么都找不到”）

### 通道 A：本机直连多源并发脚本（无 API Key、无需打开 Blender GUI）
```bash
python "<SKILL_DIR>/scripts/search_public_assets.py" "Porsche 911" --alt "992 coupe" --type model --limit 8
```
- **实测覆盖 6 大实时公开 API**（并发 ~2–4 s）：
  1. **Poly Haven**（模型/贴图/HDRI，100% CC0，免登录，24 h 本地缓存）
  2. **Sketchfab Public API**（自动跑 **CC0 优先 + 全量免费可下载** 双通道，含 `face_count`/`animated`/`archives`/许可标签；免费登录下载）
  3. **Printables GraphQL**（STL/3MF，免登录检索，需核对页面 CC 标签）
  4. **ambientCG API v2**（PBR 材质/HDRI，100% CC0，免登录）
  5. **Smithsonian Open Access 3D**（博物馆/化石/航天器真实 3D 扫描，CC0/Open Access）
  6. **GitHub Repositories API**（开源 STEP/IGES/URDF/STL/GLB/OpenSCAD/FreeCAD 工程与机器人资产）
- 常用参数：`--type all|model|cad|print|material|hdri`、`--alt "<同义/英文词>"`（可多次传）、`--cc0-only`、`--format md|json`、`--out hits.json`。

### 通道 B：Blender MCP 实时库检索（仅当 Blender GUI MCP 已连接时）
- `search_assets(source="polyhaven", query="...", asset_type="models|textures|hdris", previews=4)`（CC0 直导）
- `search_assets(source="sketchfab", query="...", previews=4)`（`import_asset` **必传 `target_size`**）
- `search_assets(source="polypizza", query="...", licence="CC0", animated=...)`（低模风格化）
> **省 Token 提示**：主对话 `> 150k` tokens 时，如需看 `previews` 缩略图，委派 `flash` 子智能体只返回最佳候选 ID 与文字理由。

### 通道 C：`search_web` 全网兜底库矩阵（按方向精准选站）

| 方向 | 优先平台（`site:` 检索） | 常见格式 | 访问/许可 |
| :--- | :--- | :--- | :--- |
| **写实道具/家具/PBR/HDRI** | Poly Haven、ambientCG、BlenderKit (Free)、Quaternius、Kenney | `.glb`/`.blend`/`.png`/`.hdr` | CC0 免登录（BlenderKit 部分需免费登录） |
| **指定真车/载具/角色/地标** | Sketchfab (Free)、**Fab (Free filter)**、CGTrader Free、TurboSquid Free、Free3D、Archive3D | `.glb`/`.gltf`/`.fbx`/`.obj` | 混合许可，多需免费登录 |
| **机械/CAD/标准件/总成** | **GrabCAD**、**TraceParts**、**McMaster-Carr**、3D ContentCentral、SnapEDA、GitHub (ROS/URDF/FreeCAD) | `.step`/`.iges`/`.sldprt`/`.stl` | 免费登录下载（注意 GrabCAD 商用条款） |
| **3D 打印功能件/摆件** | **Printables**、**Thingiverse**、**MakerWorld**、**Thangs**、ScanTheWorld (MyMiniFactory Free) | `.3mf`/`.stl`/`.step` | 免费，CC 许可逐项核对 |
| **科学/解剖/航天/文物** | **NASA 3D Resources**、**Smithsonian 3D**、**NIH 3D**、BodyParts3D / Z-Anatomy、RCSB PDB | `.glb`/`.stl`/`.obj`/`.pdb` | PD / CC0 / CC-BY-SA |
| **地形/城市/建筑** | OpenStreetMap (Blosm)、USGS / OpenTopography DEM、CC0 Models / 3D Valley 聚合站 | `.osm`/GeoTIFF/`.glb` | ODbL / PD / CC0 |

---

## 4. 三层召回阶梯（严禁搜一次没中就说“没有”）

1. **Round 1 — 精确中英双语检索**：将中文对象翻译为标准英文（如 `“保时捷 911” → "Porsche 911"`，`“机械手臂” → "robot arm"`），并发跑 `search_public_assets.py`（主词 + `--alt`）与按方向挑选的 `search_web`。
2. **Round 2 — 去修饰/代号/同义词放宽**：去掉年份/颜色/形容词，补车型底盘代号或上位词（如 `"Porsche 911"` → `"911 GT3"`, `"991"`, `"992 coupe"`, `"sports car"`）；放开 `--cc0-only` 与平台 `category` 限制，接受 **CC-BY 与免费登录下载**。
3. **Round 3 — 跨格式/跨领域借道**：
   - 做渲染/展示却找不到 `.glb`/`.fbx`？→ 去 **GrabCAD / Printables** 找 `.step`/`.stl`，导入 Blender 重拓扑/平滑/赋材质！
   - 做 3D 打印却找不到 `.3mf`/`.stl`？→ 去 **Poly Haven / Sketchfab** 找 `.glb`/`.obj`，经 `unified-cad` `cad_audit(repair=true, export_format="3mf")` 修复导出！
4. **诚实停机**：仅当 3 层检索全部跑完仍无可用免费/CC0/免费登录资源（或全为付费/破损/禁止下载）时，才判定**“未找到可用公开资源”**，严禁猜测外形或硬承诺“能建出精细一模一样的模型”。

---

## 5. 找到资源后的 4 项准入审查

1. **许可与来源记录**：在项目目录 `<project>/assets_external/SOURCES.md` 记录：名称、来源 URL、作者、许可证、是否需署名、是否需登录、下载格式与本地修改点。
2. **格式与拓扑**：优先 `.glb`/`.gltf`/`.obj`/`.fbx`/`.step`/`.stl`；避开加密私有格式。导入 Blender 时检查单位（`m` vs `mm`）与朝向（Y-up vs Z-up）；进 `unified-cad` 时 `cad_audit` 自动把 `.glb` 转 Z-up。
3. **资源与质量体检**：**先查 `face_count`**（`16 GB RAM` 环境单资产建议 `<= 300k–500k` tris，否则先减面/选低模）；下载落盘后**先跑 `qa_gate.py check`**（水密、尺寸、面数、材质缺色），3D 打印件加 `--require-watertight`。
4. **向用户说明清楚再动手**：简述「采用的资源来源、许可范围、可直接用部分、需修改部分」。

---

## 6. 两种关键交接模板

- **找到需免费登录的资源**：
  > 我在 `[平台]` 找到免费可下载资源 **`[名称]`**（许可：`[CC0 / CC-BY / ...]`，面数：`[X]`，格式：`[GLB/STEP/STL]`）：`[URL]`。该站下载需免费登录，请登录后下载到 `<项目>/assets_external/` 并告诉我；我随即在它的基础上完成 `[修改/渲染/打印修复]`。若不想登录，也可以改用免登录替代：`[候选]`。
- **三层检索后仍未找到可用免费资源**（必给 4 选 1，不瞎猜承诺）：
  1. 使用近似免费模型或简化替代版本（列出最接近的候选）
  2. 基于你提供的参考图 / 三视图重新建模
  3. 降低精度，制作概念示意 / 体块模型（耗时短）
  4. 你补充外部模型文件或参考资料后再继续处理
