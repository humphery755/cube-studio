# D8 ETL 运行实例 设计

> 日期：2026-12-24。依据：`docs/功能核查/11-缺口需求设计/01-数据集.md` D8（裁决 c 轻量平台内列表，已用户确认）。
> 前提：Airflow compose 已按 `install/airflow/README.md` 标准部署启动（webserver :8081，2026-12-24 补齐半部署态——此前仅 scheduler 在跑、REST 端口缺位）。

## 1. 意图

ETL 流水线详情页内嵌运行实例列表（拉 Airflow dagRuns：状态/耗时/触发时间/触发来源），闭合「平台内可见运行历史」；节点详情/日志跳 Airflow UI；节点级 DAG 状态图记后续增强（D8 裁决原文）。

## 2. 目标 / 非目标 / 反目标

**目标**
- 后端 `GET /etl_pipeline/api/runs/<etl_pipeline_id>`：聚合该流水线全部任务 DAG 的 dagRuns（任务名/dag_id/dag_run_id/state/start_date/end_date/耗时/external_trigger/ui_url），按 start_date 降序。
- 前端 CommonPipeline 详情页「运行实例」面板：表格渲染 + 行级跳 Airflow UI 链接。
- 错误语义：Airflow 不可达 → 显式错误响应（非静默空列表）；单 DAG 404 = 无运行记录（业务降级跳过）；非 airflow 引擎（dolphinscheduler/azkaban）→ 明确 err_msg（维持空壳语义不放大）。

**非目标**：复制 Airflow 日志能力（跳 UI）；节点级 DAG 状态图（后续增强）；azkaban/dolphinscheduler 引擎实现。

**反目标**：Airflow 挂了显示空白列表（静默）；假数据。

## 3. 约束

- `view_etl_pipeline_airflow.py` 已 984 行贴上限——**不进该文件**；REST 拉取进 `myapp/utils/etl_airflow_client.py`（105 行）、端点进 `view_etl_pipeline.py`（565 行）。
- 前端改动面：`myapp/frontend/src/pages/CommonPipeline/`（git 干净无 WIP ✓）。
- 复用 client 既有件：`require_airflow`/`dag_id`/`_auth`/`_assert_ok`/`_dag_nodes`。

## 4. Approaches

| 分歧点 | 选择 | 理由 |
|---|---|---|
| dagRuns 拉取粒度 | 全部任务 DAG 逐个拉（每 DAG limit 20）合并 | 根任务触发、传感器串联——全量合并才能看全流水线历史 |
| 404 处理 | 单 DAG 404 跳过（未提交过/已删） | `_assert_ok(allow_404=True)` 既有语义；空结果=无历史非错误 |
| 前端载体 | CommonPipeline 详情页内嵌面板（antd Table） | D8 裁决「详情页内嵌运行实例列表」 |

## 5. 实现设计

### 5.1 client：`dag_runs(pipeline)` → list[dict]

- 对 `_dag_nodes(pipeline)` 每个任务：`GET {host}/api/v1/dags/{dag_id}/dagRuns?limit=20&order_by=-start_date`（auth/timeout 复用）；响应 `dag_runs` 数组逐条映射 `{'task_name', 'dag_id', 'dag_run_id', 'state', 'start_date', 'end_date', 'external_trigger', 'ui_url': '{host}/dags/{dag_id}/grid?dag_run_id={run_id}'}`；404 → 跳过该 DAG。
- 耗时由前端算（end-start），后端不冗余派生。

### 5.2 view：`@expose_api(url='/runs/<etl_pipeline_id>', methods=["GET"])`

- 查 pipeline（不存在 raise）；引擎非 airflow → `{'err_msg': '该流水线引擎（%s）暂不支持运行实例查询'}`（业务降级文案）；airflow → `{'err_msg': '', 'runs': client.dag_runs(pipeline)}`（client RuntimeError 原样上抛=不可达显式失败）。
- 引擎字段名实现时按 ETL_Pipeline 模型实际字段核对。

### 5.3 前端：运行实例面板

- CommonPipeline 详情页增「运行实例」区块：拉 `/etl_pipeline/api/runs/<id>`；antd Table 列：任务/dag_id/状态（Tag 着色）/触发时间/耗时（end-start 人性化）/来源（手动/调度）/操作（Airflow UI 外链）；err_msg 非空 → Alert 显式展示（不静默）。

### 5.4 测试

- client 单测（mock requests）：两 DAG 各 2 条 → 合并降序；404 跳过；ConnectionError 上抛。
- view 单测（app_context + mock client）：airflow 引擎透传；非 airflow 引擎 err_msg；不存在 pipeline raise。
- 集成 `tests/etl_runs_check.py`：真实 Airflow——建 airflow 引擎流水线（2 任务）→ 提交（dagRuns 产生）→ runs API 返回非空且字段齐 → 清理。8081 不可达则明确失败（环境已部署，不跳过）。

### 5.5 验收（D8 原文对齐）

① 提交过的 ETL 流水在平台内可见运行历史（状态/耗时）；② Airflow 不可达显式报错；③ 非 airflow 引擎维持空壳语义。

## 6. 决策记录

- compose 补起 webserver 属 README 标准部署动作（非变更既有服务）；宿主机遗留 scheduler 进程与本 compose 容器互不干扰（独立 DB），不动它。
- dagRuns 每 DAG limit 20（页面可读性优先；后续可加分页）。
