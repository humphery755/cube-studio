# ETL × Airflow 真实对接设计（修复 submit/delete 空壳）

> 日期：2026-12-16。来源：`2026-12-16-shelved-features-revival-design.md` §1.2 ETL 三调度引擎空壳条目，用户裁决「走 Airflow 真实对接补实现」。否决项：统一 Argo（语义层自研量大，见 §1 裁决记录）。
> 输入尽调：仓库内无任何 Airflow 资产（install/ 无清单、requirements 无依赖）——Airflow 集群为平台外新增组件；对接面 = `ETL_Pipeline`（dag_json/config/expand/workflow）+ `ETL_Task`（template/task_args/etl_task_id）。

## 1. 问题与目标

**问题**：ETL 流水线「提交」按钮假成功——`submit_pipeline` 只返回跳转链接不调度（airflow:976-984），`delete_pipeline` 直接 `pass` 不删远程（:986-989），host 硬编码腾讯内网 `*.oa.com`。

**目标**：airflow 引擎下，ETL 编辑闭环延伸到真实调度闭环：
- 提交 → ETL 任务以 Airflow DAG 形态真实存在、按 crontab 调度（或手动触发）
- 删除 → 远程 DAG 一并删除（本地 ETL_Task 删除链路已有）
- 实例/日志 → 跳 Airflow UI 真实 DAG 视图

**非目标**：dolphinscheduler/azkaban 两引擎补实现（对接源不可得，维持空壳现状不放大）；Airflow 集群本身的部署运维文档（只交付部署清单）；平台内嵌调度实例列表（复用 Airflow UI）。

## 2. 架构：映射关系（模板参数语义倒逼的唯一解）

**一个 ETL_Task = 一个 Airflow DAG**（1:1），不是整条 pipeline 一个 DAG：

- 模板公共参数 `crontab`/`selfDepend`/`ResourceGroup` 全是**任务节点级**（templte_common_ui_config，每个任务都有），而 Airflow 的 `schedule`/`max_active_runs`/`depends_on_past` 只能挂 DAG 级 → 任务级调度计划强制 ETL_Task↔DAG 1:1；
- `ETL_Task.etl_task_id` 字段注释即「远程调度系统任务id」——上游设计本就是任务级映射，`dag_json[*].task_id` 引用平台 ETL_Task.id（view_etl_pipeline.py:242 fix_pipeline_task）；
- `selfDepend` 语义映射：自依赖→`depends_on_past=True`、单实例→`max_active_runs=1`、多实例→`max_active_runs=16`；
- pipeline 的 `dag_json` 上下游 → DAG **间**依赖：`ExternalTaskSensor`（同 `execution_date` 等待上游 DAG 对应实例完成）；
- `ETL_Pipeline.name` = DAG 前缀（`cs-{pipeline.name}-{task.name}`，`cs-` 前缀标识平台产出，防与手工 DAG 混淆）。

**DAG 结构生成机制：DAG 工厂（单向拉取，平台 DB 是唯一真源）**

Airflow 2.x 的 DAG **不能经 REST 创建**（REST 只能触发/查询/删除），只有两条路：文件同步或工厂文件。选**工厂文件**：

- Airflow dags 目录部署一个静态文件 `cube_studio_dag_factory.py`（本仓库交付物），解析器周期拉取平台只读 API（`/etl_pipeline_modelview/api/airflow/configs`，新增）全量 ETL 配置，为每个 ETL_Task 生成 DAG；
- 工厂内部用 `requests` 拉平台 API（Airflow 容器自带 requests 依赖）；
- 变更生效 = DAG 文件解析周期（默认 ~30s，对 ETL 批任务无影响）；平台侧「提交」后可选 `POST /api/v1/dags/{dag_id}/dagRuns` 立即触发首跑，否则等下一个 cron 窗口；
- **零文件同步基础设施**：无 PV 共享/git-sync/对象存储；部署动作只有「把工厂文件放进 dags 目录」（k8s ConfigMap 挂载，随部署清单交付）。

否决「平台生成 DAG 文件写共享 PV」：需要跨组件文件系统耦合（PV 与权限）、双向状态（文件删没删）、dev/prod 两套同步路径；工厂模式配置单向流、幂等、平台 DB 唯一真源。

## 3. 平台侧改动

### 3.1 配置键（config.py 双写 + overlay）

```python
AIRFLOW_HOST = ''            # 如 http://airflow.cube-studio-system:8080；空=未接入（提交按钮禁用态判定）
AIRFLOW_USER = 'admin'       # REST Basic Auth 用户
AIRFLOW_PASSWD = ''          # REST 密码
```

- 空 `AIRFLOW_HOST` 时 `pipeline_run_button` 不渲染「提交」按钮（铁律 11：无后端不提供假入口——对齐 chat-plugin/标注平台先例）；已部署环境配置后自动出现。
- dev 取值走 `.env.local`（run.sh 已有注入模式）。

### 3.2 `view_etl_pipeline_airflow.py` 空壳方法真实化（保持类接口不变）

- `submit_pipeline()`：
  1. 校验 dag_json 非空、`AIRFLOW_HOST` 已配置（未配置显式 RuntimeError，不静默）；
  2. 经平台 API 侧无需推送（工厂拉取），但**立即触发首跑**：对每个根节点 DAG `POST {AIRFLOW_HOST}/api/v1/dags/{dag_id}/dagRuns`（Airflow 2.x REST v1；同步任务无 schedule 延迟）——失败逐个收集，任一失败抛出（快速失败，不吞）；
  3. 返回 `(dag_json, redirect_url)`：dag_json 落库（既有语义保留），redirect 指向 `AIRFLOW_HOST/tree?dag_id=...`（首个根节点 DAG 的树视图）。
- `delete_pipeline()`：对该 pipeline 全部 ETL_Task 对应 DAG 逐个 `DELETE {AIRFLOW_HOST}/api/v1/dags/{dag_id}`（Airflow 2.4+；DAG 源已删时 404 视为已删——业务降级，非系统错误）；失败抛出中断本地删除（不允许本地删了远程残留的半删态）。
- `pipeline_jump_button()`：host 从 `conf['AIRFLOW_HOST']` 取（去掉 `*.oa.com` 硬编码）；目标 `/tree?dag_id=` 维持（真实 DAG 树视图）。
- host 参数：`__init__(self, pipeline, host=None)` → `host = host or conf.get('AIRFLOW_HOST')`——保持三引擎同构签名，默认值接配置。

### 3.3 平台侧新增只读 API（工厂拉取源）

`view_etl_pipeline.py` 新增 `@expose_api url='/airflow/configs'`：

- 输出：`[{pipeline_id, pipeline_name, workflow, dag_json, config}]` 中 `workflow=='airflow'` 的全量行（工厂按 dag_json 展开 ETL_Task 与上下游）；
- 权限：登录态只读（对齐平台其余 GET API 形态）；dag_json 含任务参数（SQL/DataX 命令等），敏感度同平台自身列表页。

### 3.4 工厂文件（`install/airflow/cube_studio_dag_factory.py`）

- 单文件，纯 Airflow 侧部署物：拉平台 `/airflow/configs` → 逐 ETL_Task 生成 `DAG(dag_id, schedule=crontab, max_active_runs, default_args={depends_on_past, retries…})`；
- 每任务一个执行 Operator：按 template 选型（首版 `BashOperator` 承载命令类模板，SQL/DataX 等模板参数渲染为命令——job-template 镜像体系可复用）；上游依赖任务加 `ExternalTaskSensor`；
- 网络失败处理：工厂解析时平台不可达 → 该次解析产出空集并 `logging.error`（**不**抛异常打断 Airflow 解析器；已注册 DAG 维持上次状态）——注意这是 Airflow 侧组件对外部依赖的容错（业务降级语义：平台宕机不连坐 Airflow 解析），与平台自身铁律 11 不冲突，边界记档于此。

### 3.5 部署清单（`install/airflow/`）

- `docker-compose.yaml`：dev 一键起 Airflow 2.9（standalone initdb + admin 用户 + dags 挂载工厂文件 + `AIRFLOW__CORE__LOAD_EXAMPLES=False`），对齐仓库 `install/docker/` 风格；
- `kubernetes.yaml`：官方镜像精简清单（webserver+scheduler+postgres）+ ConfigMap 挂工厂文件——对齐 `install/kubernetes/argo/` 原生 yaml 风格，不用 helm；
- 平台侧 config 指向部署地址即完成接入。

## 4. 验证

| 层 | 手段 |
|---|---|
| 单测（无需 Airflow） | submit/delete 对 REST 的调用契约：mock requests 断言 URL/方法/body/认证头；AIRFLOW_HOST 未配置抛 RuntimeError；delete 404=业务降级继续；部分失败上抛 |
| 工厂文件单测 | 工厂函数纯逻辑：给定 configs JSON → 产出 DAG 的 dag_id/schedule/max_active_runs/depends_on_past/sensor 依赖断言（dev 装 `apache-airflow` 仅为测试依赖，不进平台 requirements） |
| dev 集成 | docker compose 起 Airflow → 工厂挂载 → 平台建 ETL 流水线（airflow 引擎）→ 提交 → Airflow UI 出现 `cs-*` DAG 且 dagRun 触发 → 删除 → DAG 消失 |

## 5. 风险与对策

| 风险 | 对策 |
|---|---|
| Airflow REST 版本差异（DELETE /dags 需 2.4+） | 部署清单钉 2.9.x；运行时 DELETE 405 显式报错提示版本不满足（不静默降级） |
| 工厂拉取权限 | 平台 API 登录态：工厂用平台账号（env `CUBE_STUDIO_API_USER`/`CUBE_STUDIO_API_PWD`），清单文档明示 |
| ExternalTaskSensor 同 execution_date 匹配失败死等 | sensor 配 `timeout`/`mode='reschedule'`，参数进 DAG default_args |
| 平台宕机连坐 Airflow 解析 | 工厂容错设计（§3.4，边界已记档） |
| 三引擎选择面 | UI choices 维持三选一（上游语义），dolphin/azkaban 未接入时 submit 显式报错「引擎未接入」（fail-fast，不假成功） |
