# 多集群管理 Web 界面 + 功能核查以官方文档重核扩充（设计文档）

> 日期：2026-12-21
> 状态：草案（送 builder-check 中）
> 关联：`docs/superpowers/specs/2026-12-15-catch-up-phase1-design.md`（Phase 路线）、`docs/功能核查/`（缺口基线）

## 0. 一句话

补齐商业版的**多 K8s 集群管理 Web 界面**（Part B，代码），并把 `docs/功能核查/` 全套以 **cube-studio-docs 官方文档为权威源重核并扩充**（Part A，文档），两者有序推进：先 B 后 A。

## 1. 意图与为什么

### Part B：多集群调度链路已存在，但缺"加集群的管理入口"

调研证实：cube-studio **多集群调度链路已经完整**——

- 项目组 `expand` 有 `cluster` 字段，`view_team.py:276-281` 以下拉选择（choices 即 `CLUSTERS` 的 key）；
- 所有计算落点统一按项目组指定集群连接：pipeline / task / notebook / service / inference / nni / service_pipeline / docker，均 `K8s(project.cluster.get('KUBECONFIG'))`（`py_k8s.py:45-56` `K8s.__init__(file_path, cluster_name)` 天然支持切 kubeconfig，cluster_name 从文件名自动推导）；
- 整体资源页遍历 `CLUSTERS` 展示多集群机器/pod（`view_total_resource.py:30-34`）。

**真正的缺口**：插入一个远程集群**没有 Web 界面**——目前要手改 `config.py` 的 `CLUSTERS` + 拷 kubeconfig 文件 + 重建 configmap + 部署 watch。官方正是把"多 K8s 集群"列为**商业版特性**（`cube-studio-docs/docs/01-架构原理/商业版与开源版功能清单.md`§多资源组/多集群、`02-部署安装/部署方式/多机多集群多资源组.md`）。本 fork 走"补齐商业版缺口"路线，多集群是计划内但缺管理入口的一块。

### Part A：`docs/功能核查/` 基线陈旧，且需求真相来源已就位

现有核查体系：`00-条目清单`(173 条，从 README「功能清单」解析) → `01-核对总表`(13) → `02-逆向需求文档`(13) → `03-缺口清单`/`07-功能全集重组清单`，基线 commit `a00ac22`（2026-12-03）。

两个陈旧点：
1. **代码基线过时**：Phase 1 之后有大量补齐（数据集/ML 算子/chat 修复、ETL-Airflow 集成、service_pipeline 恢复等），a00ac22 快照已偏；
2. **需求源不全**：`cube-studio-docs`（cubestudio.vip 官方文档离线镜像，240 页，2026-12-16 抓取）**远不止 README 功能清单**——包含部署/多集群、ETL、推理大模型、数据标注、API 参考、数据库结构等专题页，是功能需求更权威、更完整的来源，此前未纳入核查。

## 2. 目标 / 非目标 / 反目标

### Part B 目标
- 提供**集群管理 Web 页面 + API**：列出各集群（读 `conf.CLUSTERS`）并用各集群 kubeconfig 探活、展示集群基础信息（节点数/CPU/内存/GPU 汇总、健康状态）。
- **新增/编辑/删除集群**：把上传的 kubeconfig 内容落盘到集群配置目录；新集群自动进入项目组 cluster 下拉与整体资源页的遍历。
- 复用现有「探活 + 节点/算力汇总」逻辑（`view_total_resource.py` 的节点遍历、`py_k8s.get_node`）。

### Part B 非目标（明确不做）
- **不做 configmap 重建 / watch 部署等 k8s 运维动作**（用户拍板：这些仍手动，文档写清手记步骤）。因此后端不需要 `kubectl apply` 能力。
- **不落数据库**（用户拍板：方案 A）。`CLUSTERS` 仍是配置源，界面是"管理入口"，不引入第二份真相。
- 不做集群级资源配额/计量（超出本次范围）。

### Part A 目标
- **刷新代码基线**到当前 working tree（替代 a00ac22 快照），使核对结论反映 Phase 1 后的真实代码。
- **纳入 cube-studio-docs 官方文档**为第二权威源，提取 README 功能清单之外的功能面与证据（多集群、ETL、推理大模型、数据标注、AIHub、API/数据库结构等）。
- 把 **Part B 做出的"多集群管理"** 作为新增功能面纳入 `07-功能全集重组清单` 与 `03-缺口清单`。

### Part A 非目标
- 不重写文档体系结构（00-10 编号、01/02/03/07 框架沿用）。
- 不做运行时验证（仍为静态核查，除非证据链要求）。

### 反目标（失败判据）
- Part B 界面只能看不能改、或登记了集群却不能真正连上（探活/调度分离失效）。
- kubeconfig 凭证被落库或被明文写进前端可读返回。
- Part A 因"官方文档是商业版"就把它一股脑当缺口，导致把"本 fork 未实现但属商业版"与"本 fork 已实现"混淆——必须逐条核对代码证据，不能照抄文档。
- 任何一处违背工程铁律（吞异常、静默降级、猜测根因）。

## 3. 约束
- Flask-AppBuilder 单体后端（`myapp/`）+ 三 React 前端；新增 view 必须加入 `myapp/views/__init__.py` 触发注册，并配 `home.py` 菜单。
- 接口注册模板：FAB 子类 `MyappFormRestApi` + `route_base` + `@expose_api`，`appbuilder.add_api(...)`（见 `view_total_resource.py`）。
- 单元测试按 `myapp/tests/` 分域；测试先行（TDD）。
- configmap `kubeflow-dashboard-config` 覆盖 cfg 镜像内 `config.py`——**改 config.py 只改镜像不生效，须同步 `overlays/config/`**；kubeconfig 目录同理（prod 还是容器内 `/home/myapp/kubeconfig/`）。
- 单文件 ≤1000 行；注释按业务语言；新增 UI 组件风格以当前项目为准。
- 数据库读写走 usql skill；schema 变更只走 alembic。
- kubeconfig 含私钥，属敏感凭证——**不得入 DB、不得进前端源码、日志不得打印内容**。

## 4. 方案

### 4.1 总体顺序：先 Part B（代码），后 Part A（文档）

原因：Part B 完成的"多集群管理"是新功能面，Part A 要把它写进 07/03；且 Part A 重核应基于含 Part B 的最新代码基线。先 B 后 A 让文档一次对齐最新代码。

### 4.2 Part B：多集群管理（`view_cluster.py` + 前端页）

**数据来源**：`conf.CLUSTERS`（`config.py:845-856`，含 `NAME/KUBECONFIG/HOST/SERVICE_DOMAIN`）。界面**只读**它做展示与探活；**写操作**落在 kubeconfig 文件 + 提供 config 修改指引。

**后端 `myapp/views/view_cluster.py`，`Cluster_View`（`MyappFormRestApi`，`route_base='/cluster/api'`）**：

- `cluster_list()`（GET）：遍历 `conf.CLUSTERS`，对每个集群用其 `KUBECONFIG` 实例化 `K8s()`，探活返回：
  - 集群名、HOST、是否可连（异常=不可达，标注而非吞掉）
  - `get_node()` 汇总：节点数、Ready 数、CPU/内存/GPU 总量（复用 `view_total_resource.py` 的节点解析口径）
- `cluster_probe(cluster_name)`（GET）：单集群探活，返回节点维度明细（IP/role/CPU/GPU/Ready）+ 一次连通性检查（`kubectl` 级别，用 `K8s().CoreV1Api.list_node` 或 `get_node`）。
- `cluster_add()`（POST）：接收 `name` + `kubeconfig` 文本 + `host`（可选 `service_domain`）。
  - 校验：name 非空、不重复、与现有 CLUSTERS key 不冲突；
  - kubeconfig 落盘：写到集群配置目录（下详），文件命名 `<name>-kubeconfig`；
  - 落盘后用该 kubeconfig **实例化 `K8s()` 探活连通**，失败则回滚（删文件）并报错——不能"登记了却连不上"；
  - 不直接改 configmap（非目标），但响应里返回 image：`CLUSTERS` 需在 config 补一段 + 需重建 configmap 的手动步骤文字（用于前端提示）。
- `cluster_edit()`（POST）：改 kubeconfig / host，同样落盘 + 探活 + 失败回滚。
- `cluster_delete()`（POST）：删除对应 kubeconfig 文件，并检查 CLUSTERS 中仍有对它的引用则提示先改 config。
- 权限：仅管理员（`g.user.is_admin()`）。

**kubeconfig 落盘目录**（Builder 裁决 4）：落盘根 = 已有 `CLUSTERS` 各 `KUBECONFIG` 的**公共目录**（取第一个集群的 `KUBECONFIG` 目录；config 有固定 kubeconfig 根则用根），**不用 `CLUSTERS[ENVIRONMENT].KUBECONFIG` 的目录**——多集群新增非 ENVIRONMENT 集群时后者会写错。文件命名 `<name>-kubeconfig`（对齐 `py_k8s.py:56` 的 cluster_name 推导：`split('/')[-1].replace('-kubeconfig','')`）。目录不存在则 `os.makedirs`。dev 经 `/home/myapp/kubeconfig` 符号链接对齐 `install/docker/kubeconfig/`。落盘后刷新内存 `conf.CLUSTERS[name] = {...}`，让项目组下拉/整体资源页**立即**可见（无需重启）。

> 说明：`conf=app.config` 全仓共享同一 Config 对象（`myapp/__init__.py:35`），`cluster_add` 运行时向 `conf['CLUSTERS'][name]` 追加，对 `view_team.py:281` 下拉与 `view_total_resource.py:30` 遍历**都即时可见**（均 request-time 读同一 dict）。**持久化**仍需管理员在 config.py/configmap 补一行（非目标，界面给指引文字）。

**前端**（Builder 裁决 3：自定义页，不走 ADUGTemplate 通用表格）：
- `ADUGTemplate`（`routerConfig.tsx:112,135-140`）是列驱动 CRUD，承载不了 kubeconfig textarea / 探活明细 / 失败回滚指引 / 自定义新增编辑语义。故新建一个 React 页面组件 + 在 `innerDynamicRouterConfig`（`routerConfig.tsx:24-59`）加一条 `menu_type:'innerRoute'` + 对应 key，`home.py` 菜单 url 指路（对齐"机器资源/资源配置(管理员)"style，home.py:627-650）。
- 页面（风格对齐现有资源页）：集群列表表格（名称/HOST/节点数/算力汇总/健康/操作）+ 新增/编辑弹窗（kubeconfig textarea + host + name，必填校验）+ 删除确认 + 探活明细（节点 IP/角色/CPU/GPU/Ready）。
- 表格与操作调用 `/cluster/api/*` 自定义 `expose_api`（`name/host/kubeconfig/probe/list/delete`）。

**测试**：
- `myapp/tests/views/test_view_cluster.py`：`cluster_list` 遍历与探活（mock `K8s`）、`cluster_add` 落盘/探活失败回滚/重名校验、`cluster_delete`、权限校验（非管理员拒绝）。mock kubeconfig 用临时目录，不依赖真实集群。

### 4.3 Part A：功能核查重核与扩充

**Builder 审校裁决（2026-12-21，见 §8）**：A1 不重跑生成器（管线输入缺失）；A2 官方文档新增面走**独立旁支清单**，保留 README 173 条主基线；A3 仅在 07/02 记档，不进 03 的 A/B 统计；A4 的 `validate_fragments` 仅对 README 173 条有效。

**阶段 A1 —— 基线刷新（脱库手工更新，不重跑生成器）**：
- **路线**：`01-核对总表/`、`02-逆向需求文档/`、`03-缺口清单.md`、`07-功能全集重组清单.md` 是生成产物，但 `items.json` / `*.frozen.json` **不在仓库**（builder 确认全仓 find 无此二输入），无法直接"重跑" `generate_docs.py`。故 A1 改为**直接编辑现有 md**：
  - 更新各 `01/02` 里已随 Phase 1 补齐功能的代码证据引用与结论（🟡/🔴 → ✅/🟡）；
  - 校准基线标注：`03`/`04`/`07` 头部的 `基于 cube-studio commit a00ac22` 改为当前 commit，注明"已手工重核至 <commit>"，避免与脚本硬编码 `a00ac22`（generate_docs.py:59/97/187）误导；
  - 把「`items.json`/frozen 输入缺失，01/02/03/04 已与脚本脱耦」记档到 `07` §11（遗留），供后续重建管线参考。

**阶段 A2 —— cube-studio-docs 官方文档纳入（独立旁支，不动 README 主基线）**：
- **载体**：`00-条目清单.md` 的语义 = README「功能清单」解析（`parse_feature_list.py`），官方文档新增条目若塞入必被 `validate_fragments.py:42` 判 `UNEXPECTED_ID` 且改变 173 总数/03/04 分母。故官方文档面用**独立旁支**：
  - 在 `07-功能全集重组清单.md` 增补「官方文档功能面（doc 源）」小节，列官方文档命中、README 之外的功能条目 + 各自代码核对结论；
  - 在 `02-逆向需求文档/` 对应域（ETL/推理/多集群/数据标注/AIHub/API/表结构）扩充或新增条目；
  - **不改** `00-条目清单` 的 173 条、**不改** 03 的 A/B 分母、**不改** 04 属实性统计。
- 重点专题（作为新增证据源）：
  - `01-架构原理/商业版与开源版功能清单.md`（最全功能对照）
  - `02-部署安装/部署方式/多机多集群多资源组.md`（多集群部署——与 Part B 闭环）
  - `03-平台使用/05-数据资产与处理/数据ETL.md`、`06-任务流与训练/任务流.md`、`07-服务化与推理/*`（推理大模型/LLM 网关）
  - `06-二次开发/API参考/*`、`数据库结构/*`（API 面与表结构证据）
- 产出：在 `02-逆向需求文档/` 新增/扩充对应域，`07` 增补 doc 源小节。

**阶段 A3 —— 多集群管理入册（只在 07/02 记，不动 03 统计）**：
- 多集群是"商业版来源 + fork 已实现"，撞 03 的 A/B 二值分类（generate_docs.py:52-53）。因 A2 走独立旁支，故：
  - 在 `07-功能全集重组清单` 的 doc 源小节**记一档**：多集群管理（登记/探活/kubeconfig 落盘/项目组集群指定），标注"本 fork 补齐（商业版常被裁剪）"，证据→ Part B 的 `view_cluster.py`；
  - 在 `02-逆向需求文档/02-算力调度.md` 反映多集群调度 + 管理两部分；
  - **不进** 03 的 A/B 统计（避免污染口径）。
  - 例外：README 功能清单里**已有**的多集群相关条目（`L31-1` 多 k8s 集群 / `L64-1` 整体资源多集群 / `L28-1` 项目组集群），其 03 结论按代码现状如实更新（如 `L31-1` 由"部分实现"细化为"多集群已实现、仅边缘集群未做"），这部分属于既有主基线的正常更新，非新增旁支。

**阶段 A4 —— 文档一致性核对**：
- `validate_fragments.py` 仍对 README 173 条有效；A1/A2 手工编辑后，手动核对 00 的下划线计数、01/02 与 03/04 的口径不回归（不重跑脚本，但对照脚本输出规则自查）。

## 5. 方案取舍

| 决策点 | 选择 | 理由 / 放弃项 |
|---|---|---|
| 集群信息落库？ | **不落库**（方案 A） | kubeconfig 是敏感凭证；与 config.py 现状一致，不养第二份真相；改动聚焦管理入口。放弃 B（新建 cluster 表）因需改所有读 `conf.CLUSTERS` 的调度/下拉/探活点，面大易漂移 |
| configmap/watch 运维 | **仍手动** | 不做 kubectl apply，权限与控制点可控；界面登记+探活+落盘 + 文档给手记。放弃"一键全链路" |
| Part B 与 Part A 顺序 | 先 B 后 A | A 要纳入 B 的功能面且基于含 B 的新基线 |
| Part B 界面后端 | FAB `MyappFormRestApi` + `expose_api` | 复用 `view_total_resource`/`view_team` 既有模式 |
| 官方文档角色 | 第二权威源，**逐条核对代码不照抄** | 避免把商业版特性误判为本 fork 缺口 |

## 6. 交给 builder 的已知项（builder-check 后已裁决，见 §8）

- ~~kubeconfig 落盘目录推导~~ → 用已有 CLUSTERS 各 KUBECONFIG 的公共目录，非 `CLUSTERS[ENVIRONMENT]`（裁决 4）。
- ~~`conf.CLUSTERS` 运行时追加是否即时可见~~ → 已确认（`conf=app.config` 全局共享，request-time 读同一 dict，§4.2 记录）。
- ~~Part B 前端形态~~ → 自定义 React 页 + `innerDynamicRouterConfig`，不走 ADUGTemplate（裁决 3）。
- ~~Part A A1 边界 / 能否重跑生成器~~ → 输入丢失，手工更新 md，不重跑；`a00ac22` 硬编码处加"已手工重核"标注（裁决 2）。
- ~~Part A A2 官方文档条目载体~~ → 独立旁支清单（07 doc 源小节 + 02 扩充），不改 README 173 主基线（裁决 1）。
- ~~Part A A3 多集群入册归类~~ → 只在 07/02 记，不进 03 A/B 统计；README 已有条目按现状如实更新（裁决 5）。
- `home.py` 菜单新项位置：对齐 home.py:627-650「资源配置(管理员)」下的 `menu_type:'api'`（builder 确认为可行模板）。

## 7. 遗留 / 下一手
- configmap 重建、watch 部署、远程集群 label 的**手动运维 SOP** 建议单独出一份增量文档（本文非目标，仅界面给指引文字）。
- 边缘集群 / Serverless 集群模式不在本次范围。
- 记档 `items.json`/frozen 输入缺失（07 §11），供后续重建 00-10 生成管线。

---

## 8. Builder 审校裁决（2026-12-21）

设计交由 fresh builder 子代理审校（读设计 + 核查仓库实现），Part B 可行性确认，Part A 提出 5 问，逐项裁决如下：

| # | Builder 问题 | 裁决 |
|---|---|---|
| 1 | A2 官方文档条目录入载体：扩 items.json（改 173 总数/03/04 分母）还是独立旁支？ | **独立旁支**。`00-条目清单` 语义=README 解析，官方条目来源不同应分列；塞 items.json 会被 `validate_fragments.py:42` 判 `UNEXPECTED_ID` 且污染 03/04 统计。官方面记 07 doc 源小节 + 扩充 02，不动 README 主基线 |
| 2 | A1 重跑生成器的输入（items.json/frozen）不在仓库，无法重跑；`a00ac22` 硬编码于 generate_docs.py | **不重跑**。直接编辑现有 01/02/03/04 md 更新证据引用与基线标注；硬编码 `a00ac22` 处注明"已手工重核至当前 commit"；输入缺失记档 07 §11 |
| 3 | Part B 前端：ADUGTemplate 通用表格 vs 自定义 React 页 | **自定义 React 页 + `innerDynamicRouterConfig`**。探活明细/kubeconfig textarea/失败回滚指引超出 ADUGTemplate 列驱动 CRUD |
| 4 | kubeconfig 落盘目录：用 `CLUSTERS[ENVIRONMENT]` 的目录会写错（多集群新增非 ENVIRONMENT 集群） | 用**已有 CLUSTERS 各 KUBECONFIG 的公共目录**，非 ENVIRONMENT 那条；文件 `<name>-kubeconfig` 对齐 `py_k8s.py:56` cluster_name 推导 |
| 5 | A3 多集群入册撞 03 的 A/B 二值（商业版来源 + fork 已实现） | 只在 07/02 记档，不进 03 A/B 统计；README 已有条目（L31-1/L64-1/L28-1）按现状如实更新 |

**Builder 确认可行的部分**（不重复问）：`conf=app.config` 全局共享、`K8s(file_path)` 按文件名推导 cluster_name、`get_node`/`node_traffic` 复用口径、注册链路（`add_api` + views/__init__ import + home.py 菜单）、`g.user.is_admin()` 权限、kubeconfig 不落库/不进前端。