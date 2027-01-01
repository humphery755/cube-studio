# D9 Label Studio 导入/导出算子 + LLM 预标注代理 设计

> 日期：2026-12-23。依据：`docs/功能核查/11-缺口需求设计/01-数据集.md` D9（含 DOC-17 折入，已用户确认）。
> 前提已打通（2026-12-23）：实例 `http://127.0.0.1:8090` health UP；`humphery@example.com` 的 DRF Token 生成并经组织级 `legacy_api_tokens_enabled=true` 启用（值在 `.env.local` 的 `LABEL_STUDIO_HOST`/`LABEL_STUDIO_TOKEN`）；API 契约从本地源码核实。

## 1. 意图

补齐「数据集 ↔ Label Studio 标注」闭环中属于本仓库的桥梁：import 算子（数据集→标注任务）、export 算子（标注结果→数据集 path 语义落盘）、LLM 预标注代理后端（DOC-17，承接 Label Studio 的 ML backend 预标注请求调 LLM）。种子 `label-studio` 条目商业占位真实化。

## 2. 目标 / 非目标 / 反目标

**目标**
- `labelstudio-import`：读本地数据集文件（CSV/JSONL/图片清单三形态）→ 构造 Label Studio 任务 JSON → `POST /api/projects/{id}/import`（源码核实 `data_import/api.py:261`，`Authorization: Token <token>`）→ 校验响应（task_ids 数量）。
- `labelstudio-export`：`GET /api/projects/{id}/export/formats` 查可用格式 → `GET /api/projects/{id}/export?exportType=<fmt>` 导出 → 落盘 `/mnt/<creator>/label-studio/export/`（对齐 dataset path 语义）。
- DOC-17 代理后端：myapp 新端点承接 Label Studio ML backend 协议（`{tasks, label_config}`，对齐 yolov8 先例 `yolov8/server.py:276`）→ 提取任务文本字段 → 调 LLM（OpenAI 兼容，`.env.local` 的 `LLM_BASE_URL`/`LLM_API_KEY`/`LLM_MODEL`）→ 按 label_config 构造预测数组返回。
- 种子 `label-studio` 条目真实化（gitpath 落地 + args 参数化 + force_update + 去商业版标记）。

**非目标**
- Label Studio 本体的安装运维（实例在外部，已运行）。
- export 后的「平台数据集表自动登记」——算子跑在 k8s 容器内无平台 DB 访问，落盘 path 对齐 dataset 语义即可，平台侧登记经数据集页面/后续 D1「保存为数据集」闭环。
- 算子镜像构建推送远程（部署动作，Phase 1 同款边界；实现用通用 python:3.9 镜像 + requests，已是种子现有 image）。
- 前端改动。

**反目标**
- Label Studio 不可达/项目不存在/格式不符时静默或假成功——一律显式失败退出非零（11-系列 D9 错误语义）。
- 代理后端吞 LLM 调用错误（系统错误上抛/显式 5xx，非空预测假应答）。

## 3. 约束

- 工作树 WIP 不触碰（本设计改动面：`job-template/job/label-studio-import/`（新目录）、`myapp/init/init-job-template.json`、`myapp/views/label_studio_proxy.py`（新文件）+ `views/__init__.py` 注册、`myapp/tests/`、根级 `tests/`——与 M 文件零重叠）。
- 种子 add-only + force_update；单文件 ≤1000 行（代理后端独立 mixin 文件，不进 view_chat.py 大文件）。
- Token 是凭据：种子参数 default 留空、集成验收从 .env.local 读——**不写死进任何入库文件**。
- 认证形态：`Authorization: Token <40位hex>`（DRF Token；组织 legacy 开关已开——label-studio MEMORY 已记对接状态）。

## 4. Approaches

| 分歧点 | 选择 | 理由 |
|---|---|---|
| 算子目录：单目录双模式 vs 双目录 | **单目录 `label-studio-import/` + `--mode import/export`** | 种子唯一条目 gitpath 已指向该目录；对齐 dataset 算子多 src_type / data-process 多 process_type 的既有范式 |
| export 数据集登记 | **落盘 `/mnt/...` 对齐 dataset path 语义，不做 DB 登记** | 算子容器无平台 DB 访问；登记闭环归平台侧（数据集页面 / D1） |
| 代理后端位置 | **新文件 `myapp/views/label_studio_proxy.py` + 注册进 `views/__init__.py`** | 模块化铁律（view_chat 已 1400+ 行不进）；独立文件便于测试 |
| 代理鉴权 | **无鉴权（对齐 yolov8 ML backend 先例）** | Label Studio 的 ML backend 调用不带认证（服务间内网调用）；开放点交 builder check 复核 |
| import 图片形态 | 清单每行一个路径 → `{"data": {"image": "<path>"}}` | Label Studio 图片任务标准形态（yolov8 先例 task['data']['image']） |

## 5. 实现设计

### 5.1 算子 `job-template/job/label-studio-import/`

`launcher.py`（≤400 行）：
- `--mode import|export`（enum 必填）；公共参数 `--label_studio_host`（必填）、`--token`（必填）、`--project_id`（int 必填）。
- import 模式：`--dataset_path`（必填，本地路径）+ `--format auto|JSON|CSV`（默认 auto：按扩展名 .jsonl/.json→JSON、.csv/.txt→CSV 或图片清单）：
  - JSONL：每行一个 JSON 对象（`{"data": {...}}` 原样、裸对象包 data）；
  - CSV：表头行决定字段，每行一个任务 `{"data": {列: 值}}`；
  - 图片清单：每行一个图片路径（http(s) 或 /mnt 路径）→ `{"data": {"image": "<path>"}}`；
  - 构造任务数组 → POST import（附 `?return_task_ids=true`——task_ids 在响应里需显式请求，源码 `data_import/api.py:166/380`）→ 校验响应（HTTP 2xx 且 task_ids 非空，否则显式报错退出非零）。
- export 模式：`--export_format`（默认 `JSON`；`all` 时先 GET formats 把可用值写日志再报错要求显式选择）+ `--only_annotated`（bool，默认 true——builder check Q2 裁决：LS 同步导出默认 `download_all_tasks=False` 只导已标注任务（`data_export/api.py:247-250`），该默认与 D9「标注后数据集」语义一致，但必须**显式参数化**而非静默丢未标注任务）：
  - GET formats → 校验所选格式在列 → GET export?exportType=（`--only_annotated` 为 false 时附 `download_all_tasks=true`）→ 落盘 `--save_path`（必填）→ 校验文件非空。
- 全部 HTTP 失败（连接/401/404/5xx）→ 明确错误消息 + 非零退出（401=Token 无效、404=项目不存在，消息区分）。
- 依赖 requests（通用 python:3.9 镜像内已有）。

**种子真实化**（`label-studio` 条目）：
- `force_update: true`；gitpath 保持 `/job-template/job/label-studio-import`（目录落地后非悬空）；image 保持 `ccr.ccs.tencentyun.com/cube-studio/python:3.9`；command `python3 launcher.py`；describe 去「(商业版)」→「标注数据集导入导出（Label Studio 对接）」；expand 去 enterprise；volume 对齐 `/data/k8s/kubeflow/pipeline/workspace/(hostpath):/mnt/`（import 读 / export 写都经 /mnt）。
- args 参数组「标注对接」：`--mode`（enum import/export，default import）、`--label_studio_host`（str）、`--token`（str，default 空，describe 提示从 Label Studio 账号设置获取）、`--project_id`（int）、`--dataset_path`（str，import 用）、`--format`（enum auto/JSON/CSV，default auto）、`--export_format`（enum 主要值，default JSON）、`--only_annotated`（bool，default true，export 用）、`--save_path`（str，export 用）。

### 5.2 DOC-17 LLM 预标注代理后端

`myapp/views/label_studio_proxy.py`（新文件）：
- 路由（builder check Q1 裁决 2026-12-23：按 ML backend 注册协议的 **base URL + 三动词后缀**，`/proxy/labelstudio/<field>/<model_type>` 是 base）：`POST .../predict` 主力端点（请求体 `{tasks, project, label_config, params}`，源码核实 `ml/api_connector.py:218-222`）；`POST .../setup` 秒回桩（LS 注册流程强制先 health 后 setup——`ml/serializers.py:105-110`，只实现 predict 无法在 LS 项目上注册成功）；`GET .../health` 秒回桩 `{"status": "UP"}`（LS 探活超时仅 1 秒，`api_connector.py:31`）。field=任务数据里的文本字段名，model_type=记录用模型标识。
- **集成端到端分级**（builder check Q1(b)/Q3 裁决）：集成脚本先探测完整链路（LS 注册本 ML backend → LS 触发预标注 → 预测入库）——先试 `127.0.0.1:8080`（fork 默认 `ML_BLOCK_LOCAL_IP=True` 预期被拒）→ 再试宿主机局域网 IP（flask 监听 0.0.0.0，可能绕过 local 判定）→ 均不通则降级为直连端点验证响应形态 + 记档环境受限项（**不为此改动用户运行中的实例启动配置**）。
- 协议（ML backend 标准，对齐 yolov8 先例）：请求体 `{tasks: [{data: {...}}], label_config: <XML str>}`；解析 label_config 取 `from_name`/`to_name` 与 `Label` 值清单（Choices 形态）。
- 处理：每任务取 `task['data'][<field>]` 文本 → LLM 调用（OpenAI 兼容 `POST {LLM_BASE_URL}/chat/completions`，requests.post 对齐 view_chat 模式，prompt=按候选标签单选）→ 映射到合法标签 → 返回 `[{model_version: 'llm-proxy', result: [{from_name, to_name, type: 'choices', value: {choices: [<标签>]}}]}]`（每任务一项；LLM 非法输出→该任务 result 空数组，**整批 LLM 不可达→5xx** 不假应答）。
- 配置缺失（LLM_BASE_URL/LLM_API_KEY 未配置）→ 请求时显式 500 带明确 message（铁律 11）。
- 注册：`myapp/views/__init__.py` 增 import（漏注册路由整组消失——注册链路铁律）。

### 5.3 测试

- 算子单测 `job-template/job/label-studio-import/tests/test_launcher.py`（mock requests，PYTHONPATH discover）：
  - import 三形态任务构造（JSONL 裸对象/CSV 表头/图片清单）；
  - 响应校验（非 2xx/缺 task_ids → SystemExit 非零）；
  - export：formats 校验（所选不在列 → 报错）、导出落盘非空；
  - 401/404 错误消息区分。
- 代理后端单测 `myapp/tests/views/test_label_studio_proxy.py`（mock requests + app_context）：
  - label_config 解析（from_name/to_name/choices）；
  - LLM 输出映射到合法标签、非法输出丢弃（result 空数组）；
  - LLM 不可达 → 5xx 不假应答；配置缺失 → 500 明确消息；
  - 路由注册（/proxy/labelstudio/... 可达）。
- 集成 `tests/label_studio_check.py`（对齐 phase1 集成模式，真实实例 + .env.local Token）：
  - 建临时项目（文本分类 label_config）→ import CSV（2 任务）→ GET tasks 验证 → **经 API 给 2 任务各写 1 条标注（`POST /api/tasks/<id>/annotations`，builder check Q2 裁决：不写标注则 annotated-only 导出为空、往返验证流于形式）** → export JSON → 落盘校验（含标注内容）→ finally 删除项目；
  - DOC-17 代理：mock LLM（或真实 LLM——LLM_API_KEY 在 .env.local）→ 直连 predict 端点验证响应形态；再按 §5.2 集成端到端分级探测（127.0.0.1 → 局域网 IP → 降级记档）。
- 种子契约测试：`label-studio` 条目断言（force_update、gitpath 非悬空且目录存在、describe 无商业版、expand 无 enterprise、args 参数集与 --mode choice）。

### 5.4 验收（11-系列 D9 原文对齐）

① 集成脚本走通「数据集导入→（预标注）→导出落盘」往返（真实实例）；② 全程错误语义显式（401/404/不可达非假成功）；③ 种子契约测试过；④ 无静默失败（LLM/LabelStudio 系统错误上抛）。

## 6. 决策记录（my calls）

| 决策 | 理由 |
|---|---|
| 单目录双模式 | 种子 gitpath 既指此目录；对齐 dataset/data-process 多模式范式 |
| export 不做平台 DB 登记 | 算子容器无 DB 访问；path 语义对齐即可，登记归平台侧闭环 |
| 代理无鉴权 | 对齐 yolov8 ML backend 先例（服务间内网调用）；builder check 复核 |
| import auto 格式按扩展名判定 | CSV/JSONL/图片清单三形态覆盖设计要求；显式 --format 可覆盖 |
| LLM prompt 用候选标签单选 | label_config 的 Choices 形态天然约束输出域；非法输出丢弃为空预测 |

**无人值守模式裁决（2026-12-23，用户授权「以合理性设计为原则」）**：
- Q1 路由三动词形态（predict/setup/health）——LS 注册机制强制（只 predict 无法注册），对齐 yolov8 先例；
- Q1(b)/Q3 端到端分级探测——完整链路优先，ML_BLOCK_LOCAL_IP 挡路则降级直连+记档，不动用户实例配置；
- Q2 export 显式 `--only_annotated` 参数（默认 true 对齐 D9「标注后数据集」语义，静默丢数据违反反目标精神）；集成脚本 export 前经 API 写标注。
- import 校验 task_ids 需 `?return_task_ids=true`（源码核实的响应形态要求）。

## 7. 遗留给计划

- label_config 解析的具体 XML 结构（实现时对齐集成项目实际 XML）。
- export_format 枚举的完整值集（以 formats 响应为准，计划时用真实实例查一次）。
- 代理 prompt 模板细节与 LLM 响应解析容错。
