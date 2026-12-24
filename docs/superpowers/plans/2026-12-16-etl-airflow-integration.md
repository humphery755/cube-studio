# ETL × Airflow 对接实现计划

> Spec：`docs/superpowers/specs/2026-12-16-etl-airflow-integration-design.md`（执行者需先读设计文档）。
> 约束沿用 revival 计划 Global Constraints（不 commit、config.py 双写、bundle 不涉及、单测命令 `bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/...'`）。

## 关键实现约束（执行者必读）

- **`view_etl_pipeline_airflow.py` 已 ~990 行贴上限**：REST 逻辑一律进新模块 `myapp/utils/etl_airflow_client.py`，airflow 文件只改薄调用层（净行数≈0）。
- **`run_button` 判空**：`AIRFLOW_HOST` 未配置时 airflow 引擎 `pipeline_run_button` 返回空列表（无后端不渲染假入口，对齐 chat-plugin 先例）。
- **三引擎动态 import 不变**：`importlib.import_module('..._' + workflow)` 契约保持；dolphin/azkaban 维持现状（未接入时其 submit 空壳行为不变，不在本批触碰——Airflow 先行验证）。
- 工厂文件把「配置→DAG 参数」做成纯函数（`build_dag_specs`），测试无需装 airflow。

---

### Task 1: config.py 双写 AIRFLOW_* 三键

- `myapp/config.py` 与 `install/kubernetes/cube/overlays/config/config.py` 同位置追加：`AIRFLOW_HOST=''`、`AIRFLOW_USER='admin'`、`AIRFLOW_PASSWD=''`（注释：空 host=未接入，提交按钮不渲染；dev 经 .env.local 透传，run.sh load_env_file 已支持零改动）。
- 验证：两文件 diff 一致；`flask` 启动无异常。

### Task 2: REST 客户端 `myapp/utils/etl_airflow_client.py`（TDD 先测）

- 函数：
  - `require_airflow()` → host 非空或 RuntimeError（含提示「未配置 AIRFLOW_HOST」）
  - `dag_id(pipeline_name, task_name) -> 'cs-{pipeline}-{task}'`
  - `root_task_names(pipeline)`（dag_json 中无 upstream/被无人指向的任务）
  - `submit(pipeline) -> (dag_json_str, redirect_url)`：对每个根 DAG `POST {host}/api/v1/dags/{dag_id}/dagRuns`（Basic Auth）；任一非 2xx 上抛（含响应体）；redirect=host + `/tree?dag_id={首个根dag}`
  - `delete(pipeline)`：对 dag_json 全部任务 DAG `DELETE {host}/api/v1/dags/{dag_id}`；404=已删继续；其余非 2xx 上抛
- 测试 `myapp/tests/utils/test_etl_airflow_client.py`（mock requests）：URL/方法/认证头/body 断言；host 未配置抛 RuntimeError；delete 404 继续、500 上抛；submit 部分失败上抛。

### Task 3: airflow 引擎调用层真实化（`view_etl_pipeline_airflow.py` 净零增行）

- `__init__(self, pipeline, host=None)`：`self.host = host or conf.get('AIRFLOW_HOST')`
- `submit_pipeline()` → `return client.submit(self.pipeline)`
- `delete_pipeline()` → `client.delete(self.pipeline)`
- `pipeline_jump_button()`：host 已是 self.host（构造注入），仅去除 `*.oa.com` 硬编码默认值
- `pipeline_run_button()`：`AIRFLOW_HOST` 空 → `return []`
- 测试 `myapp/tests/views/test_etl_airflow_engine.py`：run_button 判空两态；submit/delete 委托调用（mock client）。

### Task 4: 平台只读 API `/airflow/configs`

- `view_etl_pipeline.py`（553 行，+~30 行内）新增 `@expose_api`：查询 `workflow=='airflow'` 全量行，输出 `[{pipeline_id, pipeline_name, workflow, dag_json, config}]`。
- 测试（app context，对齐 test_home_menu 模式）：仅 airflow 行、字段齐。

### Task 5: 工厂文件 `install/airflow/cube_studio_dag_factory.py`

- 纯函数 `build_dag_specs(configs) -> [ {dag_id, schedule, max_active_runs, depends_on_past, command, sensors:[{dag_id, task_id}]} ]`（映射规则见设计 §2：selfDepend 三态、crontab、dag_json 上下游→sensors）。
- Airflow 壳：`for spec in build_dag_specs(fetch_configs()): 生成 DAG + BashOperator + ExternalTaskSensor`；平台不可达 → log error 产出空集（不抛）。
- 测试 `myapp/tests/utils/test_etl_airflow_factory.py`：**只测 `build_dag_specs` 纯函数**（不 import airflow）——给定两任务一依赖的 configs，断言 dag_id/schedule/max_active_runs/depends_on_past/sensors。

### Task 6: 部署清单 `install/airflow/`

- `docker-compose.yaml`：airflow 2.9.x standalone（LOAD_EXAMPLES=False、dags 卷挂工厂文件、env 传平台地址/账号）；`README.md` 接入三步（起 compose → 拷工厂文件进 dags → .env.local 加 AIRFLOW_*）。
- `kubernetes.yaml`：webserver+scheduler+postgres 精简清单 + ConfigMap(工厂文件)（对齐 argo/ 目录风格）。

### Task 7: 汇总验证

- 全部新单测 + 既有 ETL 无关测试无回归（beat/menu/priority 等）。
- dev 集成（可选，记档依赖）：compose 起 Airflow → 提交 → UI 见 `cs-*` DAG → 删除 → 消失。
- 交付说明：双写文件清单、.env.local 追加键（不打印值）、未验证项（运行时 Airflow 交互）如实记档。
