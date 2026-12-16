# 追赶商业版 Phase 1 实施计划（数据集 → ML/DL → LLM）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 按 spec 三档优先级补齐数据集上传/探索/sqllab 真执行、data-process 23 算子 + ml-process 算法族、chat 多模态与 ChatLog。

**Architecture:** 平台侧（myapp Flask/FAB 视图 + React 前端）走「纯函数模块 + 视图薄接线」；算子侧（job-template/job/）走「单 launcher + 处理器注册表 + 独立镜像」；种子侧走 force_update 显式更新通道。全部验证先单测（unittest）后 dev 栈集成。

**Tech Stack:** Python 3.11 (.venv) + Flask-AppBuilder + SQLAlchemy 1.4 + pandas/sklearn/xgboost/lightgbm/catboost/statsmodels；React + antd + CRA（不构建产物）；unittest。

**Spec:** `docs/superpowers/specs/2026-12-15-catch-up-phase1-design.md`（含 23 算子参数表 §6.1、决策记录 §10——本计划不重复该表，执行时对照）

## Global Constraints

- **不执行任何 git add/commit/stash**（用户未要求提交；工作树含其未提交 WIP：MEMORY.md、docs/superpowers/specs/2026-12-15-run-sh-design.md、install/docker/requirements.txt、myapp/create_db.py、myapp/frontend/package.json、package-lock.json、src/{App.test.tsx,App.tsx,components/MixSearch,components/ModalForm,pages/ADUGTemplate}.tsx、myapp/migrations/versions/b7c4e1a9d2f3_.py、run.sh、tests/run_sh_test.sh、myapp/test_*.py）。例外：install/docker/requirements.txt 允许**追加一行** presto 依赖；MEMORY.md 只允许在文末**追加**记录。不重排/不改写 WIP 文件既有内容。
- 工程铁律：解决根因、禁 catch-and-swallow、禁静默降级、系统错误（连接失败/超时）快速失败用 ERROR 日志、业务降级用明确提示、文件 ≤1000 行、函数只在真实逻辑时存在、中文业务注释、异常上抛。
- 数据库：查询走 usql skill；应用自身迁移走 `.venv/bin/python myapp/bin/myapp db upgrade`；种子装载走 `.venv/bin/python myapp/bin/myapp init`。命令需 env：`bash -c 'set -a; source .env.local; set +a; FLASK_APP=myapp:app PYTHONPATH=. .venv/bin/python …'`。**不得打印 .env.local 的值**。
- 测试统一 unittest；直接运行（非 pytest）。新模块单测放 `myapp/test_<模块>.py`（myapp 根，对齐 test_migration_b7c4e1a9d2f3.py 惯例）；算子测试放 `job-template/job/<算子>/tests/`，运行方式 `cd job-template && PYTHONPATH=job/<name> ../../.venv/bin/python -m unittest discover -s job/<name>/tests -v`。
- GateGuard 钩子会拦会话首条 Bash 与新路径首次 Write/Edit：在消息中陈述事实后原样重试即可。
- dev 栈：后端 `./run.sh dev start --no-frontend`（:8080，admin/admin）；前端 dev server `cd myapp/frontend && PROXY_TARGET=http://localhost:8080 npm run start`（:3000）。Redis 故障（MISCONF）已知，不做代码兜底。
- 镜像 tag 定死：data-process/ml-process 均为 `20261215`；镜像名 `ccr.ccs.tencentyun.com/cube-studio/{data-process,ml-process}:20261215`。不 push（无凭证）。

## Review Focus

1. **上传目录经 /static 对外可服务**：html/svg/可执行后缀必须被拒（XSS 面）→ Task 1 `test_clean_upload_filename_rejects_html_and_path` + `test_save_upload_stream_over_limit_removes_partial_file`（半成品不得残留）。
2. **探索遇非表格/超大文件/坏编码**：必须明确报错，不得静默返回空表或抽样 → Task 1 `test_find_table_file_returns_none_for_zip_only` + Task 2 Step 5 集成断言。
3. **sqllab 任何引擎失败必须 status=failure**（原缺陷是「不执行却标 success」）→ Task 3 Step 6 集成断言坏 URI → failure+err_msg（改造后 handle_task 无引擎分支短路）。
4. **算子参数形态容错**：平台把 list 参数序列化成 JSON 数组字符串下发、空值参数不下发、bool 只给参数名 → Task 6 `test_parse_input_list_*` + `test_launcher_rejects_unknown_process_type`。
5. **chat 未配置多模态必须返回明确错误文本而非 500；ChatLog 任何退出路径必须终态** → Task 16 `test_all_four_raise_not_configured_without_url` + Task 20 集成断言（status=1 + message 含「未配置」；ChatLog 行 answer_status 为成功/失败而非遗留 created）。

---

## 档 1：数据集

### Task 1: `myapp/utils/dataset_files.py` 纯函数模块

**Files:**
- Create: `myapp/utils/dataset_files.py`
- Test: `myapp/test_dataset_files.py`

**Interfaces (Produces，后续任务直接消费):**
```python
ALLOWED_UPLOAD_SUFFIXES = {'png','jpg','jpeg','txt','csv','tsv','json','jsonl','wav','mp3','mp4','zip','gz'}
class DatasetFileError(ValueError): ...          # 校验失败 → view 转 400
class DatasetFileTooLarge(Exception): ...        # 超限 → view 转 413
def resolve_local_path(virtual_path: str, static_root: str) -> str
    # '/mnt/x' → '<static_root>/mnt/x'；'/data/k8s/kubeflow/<x>' → '<static_root>/<x>'；其余原样
def find_table_file(path_text: str, static_root: str) -> tuple[str, str] | None
    # 逐行解析；目录取 data.csv（既有约定）；返回 (虚拟路径, 本地路径)；无可读表格返回 None
def read_table(local_path: str, nrows: int | None = None) -> pandas.DataFrame
    # .csv/.tsv/.json/.jsonl 按后缀；nrows 仅对 csv/tsv 生效（json 全读）；未知后缀 ValueError
def profile_dataframe(df: pandas.DataFrame) -> list[dict]
    # 每列 {name,dtype,non_null,missing,missing_rate,nunique,stats|None,top_values|None}；数值列 stats 含
    # min/max/mean/median/q25/q75/std；非数值列 top_values 取 top5 {value,count}；NaN→None；全部 JSON 可序列化
def preview_rows(df: pandas.DataFrame, rows: int, cell_limit: int = 200) -> dict
    # {'rows':[{'row_idx':i,'row':{col:val},'truncated_cells':[col]}]}；超长单元格截断并记列名；NaN→''
def clean_upload_filename(filename: str) -> str
    # secure_filename + 后缀白名单；清洗后为空或后缀不在白名单 → DatasetFileError
def build_upload_target(username: str, filename: str, static_root: str, now: datetime.datetime) -> tuple[str, str]
    # (虚拟路径 /mnt/<user>/dataset-upload/<YYYYmmddHHMMSS>_<filename>, 本地路径)；username 非法字符 → DatasetFileError
def save_upload_stream(stream, local_path: str, max_bytes: int) -> int
    # 1MB 分块写；累计超 max_bytes → 删除半成品并抛 DatasetFileTooLarge；返回写入字节数
```

- [ ] **Step 1: 写失败测试** `myapp/test_dataset_files.py`，unittest.TestCase，覆盖 Review Focus 1/2 与上面每个函数的主路径+边界。命名与关键断言：
  - `test_resolve_local_path_maps_mnt_and_kubeflow_prefixes`（'/mnt/a' → root+'/mnt/a'；'/data/k8s/kubeflow/global/x' → root+'/global/x'；'/other' 原样）
  - `test_find_table_file_prefers_data_csv_in_directory`（tmp 目录放 data.csv）
  - `test_find_table_file_returns_none_for_zip_only`
  - `test_read_table_supports_csv_tsv_json_jsonl`（四格式各构造 2 行）
  - `test_profile_dataframe_numeric_and_categorical`（数值列 stats 精确断言；文本列 top_values=[{'value':'m','count':2},...]）
  - `test_preview_rows_truncates_long_cells`（201 字符单元格 → 截断 200 + truncated_cells 记列名）
  - `test_clean_upload_filename_rejects_html_and_path`（'a.html'、'a.svg'、'../../etc/passwd' → DatasetFileError；'数据.csv' → 保留安全名）
  - `test_build_upload_target_layout_and_prefix`（前缀 `YYYYmmddHHMMSS_`；username 'a/../b' → DatasetFileError）
  - `test_save_upload_stream_over_limit_removes_partial_file`（io.BytesIO(b'x'*11)，max_bytes=10 → DatasetFileTooLarge 且目标文件不存在）
- [ ] **Step 2: 运行确认失败** `bash -c 'cd <repo> && .venv/bin/python -m unittest myapp.test_dataset_files -v'` → 全部 ERROR（ModuleNotFoundError）
- [ ] **Step 3: 实现** `myapp/utils/dataset_files.py`。要点：secure_filename 用 werkzeug；分块写用 `stream.read(1024*1024)`；profile 的 numpy 类型用 `float()/int()` 归一化、NaN→None；无 Flask 依赖（static_root 作为参数传入）。
- [ ] **Step 4: 运行确认通过** 同 Step 2 → 全绿
- [ ] **Step 5: 回归** `.venv/bin/python -m unittest myapp.test_create_db myapp.test_migration_b7c4e1a9d2f3 -v` → 既有测试不回归

### Task 2: view_dataset 接线（上传/探索/preview 真实化）

**Files:**
- Modify: `myapp/views/view_dataset.py`（+~90 行）
- Modify: `myapp/models/model_dataset.py`（icon_html 链接，2 行）
- Test: `tests/phase1_dataset_check.py`（集成脚本，非 unittest）

**Interfaces:**
- Consumes: Task 1 全部函数；`conf.get('DATASET_UPLOAD_MAX_MB', 500)`、`conf.get('DATASET_EXPLORE_MAX_MB', 200)`、`conf.get('DATASET_EXPLORE_MAX_ROWS', 500)`。

- [ ] **Step 1: 端点实现**（view 是薄接线，逻辑已由 Task 1 测过）
  - `@expose_api(description="上传样本文件", url="/upload_file/", methods=["POST"]) def upload_file(self)`：`request.files.get('file')` 缺失 → 400 `{"status":1,"message":"缺少文件字段 file"}`；`clean_upload_filename` 的 DatasetFileError → 400；`save_upload_stream` 的 DatasetFileTooLarge → 413；成功 → 200 `{"status":0,"result":{"path":虚拟路径,"size":字节数}}`。static_root 用 `os.path.join(app.root_path, 'static')`。用户名 `g.user.username`。
  - `@expose_api(description="一键探索表格数据集", url="/explore/<dataset_id>", methods=["GET"]) def explore(self, dataset_id)`：按 id 查 Dataset（无 → 404 结构）；权限同 `download_dataset`（非 owner/非 `*`/非 admin → 401）；`find_table_file` 为 None → `{"status":1,"message":"未找到可读表格文件（表格数据集需含 data.csv 或 csv/tsv/json/jsonl 文件），无法一键探索"}`；文件大小超 `DATASET_EXPLORE_MAX_MB` → 明确 message；成功 → `{"status":0,"result":{"dataset":{id,name,label,version,path},"file":虚拟路径,"size":字节,"shape":{rows,columns},"columns":profile_dataframe(...),"head":preview_rows(df, rows)["rows"]}}`。`rows` 参数默认 50、上限 `DATASET_EXPLORE_MAX_ROWS`（超限取上限值并在 result 里带 `"rows_clamped": true`）。
  - `preview(self)` 真实化：按路径参数 name（+version）查 Dataset；`segment` 有值且在 `json.loads(dataset.segment)` 中 → 用该分区列表（`path_text`）找表格，否则用 `dataset.path`；返回 `preview_rows(df, 50)` 的结构；找不到 → 保持结构但 rows 空列表 + `{"message":"未找到可读表格文件"}`。**原返回 JSON 结构不变**（rows/row_idx/row/truncated_cells）。
  - `model_dataset.py` `icon_html` 的 `link_url` 改 `/frontend/datasetExplore?dataset_id={self.id}`。
- [ ] **Step 2: 语法检查** `.venv/bin/python -m py_compile myapp/views/view_dataset.py myapp/models/model_dataset.py` → 0
- [ ] **Step 3: 写集成脚本** `tests/phase1_dataset_check.py`：`app.test_request_context()` + `g.user = <admin user>`，直接实例化 `Dataset_ModelView_Api()` 调用方法（逻辑/DB/文件系统验证，HTTP 鉴权由 FAB 提供、Task 4 浏览器走查覆盖）。场景：①构造 FileStorage multipart 上传 → 断言返回 path 存在于 `static/mnt/...`；②上传 `.html` → 400；③创建 Dataset(path=上传文件) → explore 断言 columns 含数值 stats、head 非空；④path 只有 zip → status 1 且 message 含「未找到可读表格文件」；⑤preview 按 name 调用断言 rows[0].row 含真实列。退出码 0/1，打印逐项 PASS/FAIL。
- [ ] **Step 4: 起后端** `./run.sh dev start --no-frontend` → healthy
- [ ] **Step 5: 运行集成脚本** `bash -c 'set -a; source .env.local; set +a; FLASK_APP=myapp:app PYTHONPATH=. .venv/bin/python tests/phase1_dataset_check.py'` → 全部 PASS

### Task 3: sqllab 引擎真实执行

**Files:**
- Create: `myapp/utils/sqllab/query_exec.py`
- Modify: `myapp/utils/sqllab/base_impl.py:41-90`（handle_task）
- Modify: `myapp/views/view_sqllab.py:31-47,104-107`
- Modify: `install/docker/requirements.txt`（追加一行 `presto-python-client==0.8.4  # sqllab对接presto（PyHive presto dialect 依赖）`）
- Test: `myapp/test_sqllab_query_exec.py` + `tests/phase1_sqllab_check.py`（集成）

**Interfaces (Produces):**
```python
# myapp/utils/sqllab/query_exec.py
SUPPORTED_ENGINES = {'mysql': 'mysql', 'postgres': 'postgresql', 'clickhouse': 'clickhouse', 'hive': 'hive', 'presto': 'presto'}
def execute_query(engine_arg1: str, engine_uri: str, sql: str) -> pandas.DataFrame
    # 未知引擎 RuntimeError('引擎未实现: '+engine_arg1)；create_engine(uri)；dialect 与标签不匹配 RuntimeError；
    # pd.read_sql_query 执行；连接/语法错误原样上抛（不吞不降级）
```

- [ ] **Step 1: 写失败测试** `myapp/test_sqllab_query_exec.py`：
  - `test_rejects_unknown_engine`（'impala' → RuntimeError 含「引擎未实现」）
  - `test_rejects_dialect_mismatch`（engine_arg1='clickhouse', uri='sqlite://' → RuntimeError 含「不匹配」）
  - `test_executes_query_against_mysql`（`@skipUnless` 环境变量 `PHASE1_TEST_MYSQL_URI` 存在；执行 `select 1 as a, 'x' as b limit 1` → DataFrame 2 列 1 行）——该 URI 在 Step 4 从 .env.local 的库连接信息构造（变量名先 `grep -n 'SQLALCHEMY_DATABASE_URI' myapp/config.py` 确认读取的环境变量，不打印值）
  - `test_connection_failure_propagates`（mysql URI 指向 127.0.0.1:1 → 上抛 OperationalError，绝不被吞）
- [ ] **Step 2: 运行确认失败**（前三个 FAIL/ERROR，skipUnless 的按环境）
- [ ] **Step 3: 实现 query_exec + 重构 handle_task**：`handle_task` 中 `if q.engine_arg1 in ['mysql','postgres']:` 整块替换为 `result = execute_query(q.engine_arg1, q.engine_arg2, q.qsql)` + `result.to_csv(save_path, encoding='utf-8-sig', index=None, header=True)`；同时修复 except 分支里 `q` 可能为 None 时 `q.err_msg=` 的 AttributeError（`if q:` 保护，否则 re-raise 原异常——缺失记录属系统错误）。view_sqllab：`engine_impls`/`db_uri_demo` 删除 impala 两处；`sqllab_config` 历史回填循环改为 `if success_uri[0] in all_uri:` 过滤（spec §5.3 裁决）。
- [ ] **Step 4: 装依赖** `bash -c '.venv/bin/python -m pip install presto-python-client==0.8.4 pyhive==0.7.0'`（失败再挂代理 `export https_proxy=http://127.0.0.1:10086` 重试）；预置 `PHASE1_TEST_MYSQL_URI` 环境变量后跑 Step 1 测试全绿。
- [ ] **Step 5: 写集成脚本** `tests/phase1_sqllab_check.py`（app context）：①建 `Sqllab_Query(engine_arg1='mysql', engine_arg2=<dev库 URI>, qsql='select 1 as a limit 1')` → 直接调 `handle_task(qid, username='admin')` → 断言 `q.status=='success'` 且结果 CSV 存在、`get_result` 首行 `['a']`；②坏 URI（127.0.0.1:1）→ 断言 `q.status=='failure'` 且 `q.err_msg` 非空——**这是假成功消除的直接证据**。
- [ ] **Step 6: 运行集成** 同 Task 2 Step 5 方式 → PASS（打印两条 status/err_msg 摘要）

### Task 4: 前端两页面 + 路由 + 菜单

**Files:**
- Create: `myapp/frontend/src/api/datasetApi.ts`
- Create: `myapp/frontend/src/pages/DatasetUpload/DatasetUpload.tsx` + `.less`
- Create: `myapp/frontend/src/pages/DatasetExplore/DatasetExplore.tsx` + `.less`
- Modify: `myapp/frontend/src/routerConfig.tsx`（innerDynamicRouterConfig +2 项）
- Modify: `myapp/views/home.py`（媒体数据分组 +1 菜单项）
- Modify: `myapp/views/view_dataset.py`（path 字段 description 链接，1 行）

**Interfaces (Produces):**
```ts
// datasetApi.ts（对齐 dataSearchApi.ts 的 axios 用法）
export const uploadDatasetFile = (file: File): Promise<AxiosResponse<any>> // POST /dataset_modelview/api/upload_file/ FormData
export const getDatasetExplore = (dataset_id: number | string, rows?: number): Promise<AxiosResponse<any>> // GET /dataset_modelview/api/explore/<id>
```

- [ ] **Step 1: 页面实现**。风格对齐 DataSearch/ADUGTemplate（函数组件、antd 组件、LoadingStar、注释中文）：
  - `DatasetUpload`：`Upload.Dragger`（`customRequest` 调 `uploadDatasetFile`）；上传成功后把 `{文件名, 大小, path}` push 进本地 state 列表，Table 展示，path 列用 `Typography.Text copyable`；失败 message.error 展示后端 message。页面顶部说明「上传后把路径填入数据集的容器内路径字段」。
  - `DatasetExplore`：`useLocation().search` 取 `dataset_id`；`getDatasetExplore` 拉数据；Descriptions 展示 name/label/version/path/size/shape；Tabs 两个：「列统计」Table（columns: name/dtype/non_null/missing_rate/nunique + stats 或 top_values 展开渲染）、「数据预览」Table（列名取 head 首行 keys，分页 10）；status=1 → `Alert` 展示 message；loading → LoadingStar。
  - `routerConfig.tsx` innerDynamicRouterConfig 追加：`{path:'/datasetUpload', title:'样本上传', key:'dataset_upload', icon:'', menu_type:'innerRoute', isCollapsed:true, element: lazy2Compont(...)}` 与 `{path:'/datasetExplore', title:'数据探索', key:'dataset_explore', icon:'', menu_type:'innerRoute', isCollapsed:true, element: lazy2Compont(...)}`。
  - `home.py` 媒体数据 children（dataset 之后）追加：`{"name": 'dataset_upload', "title": __('样本上传'), "icon": <复用 dataset 菜单同一 svg 字符串>, "menu_type": "innerRoute", "url": "{host}/frontend/datasetUpload".format(host=request.host_url.strip('/')) if request else '/frontend/datasetUpload'}`（模式对齐 data_search 菜单项 home.py:128-136）。
  - `view_dataset.py` path 字段 description 的 `<a .../notebook_modelview/api/entry/jupyter...>上传文件</a>` 改为 `<a target="_blank" href="/frontend/datasetUpload">上传文件</a>`（文案不变）。
- [ ] **Step 2: 类型检查** `cd myapp/frontend && npx tsc --noEmit` → 无错误（若报 WIP 前端文件既有错误，记录并确认非本次引入）
- [ ] **Step 3: 起前后端** `./run.sh dev start --no-frontend` + `cd myapp/frontend && PROXY_TARGET=http://localhost:8080 npm run start`（后台）
- [ ] **Step 4: 浏览器走查（chrome-devtools）** 登录 admin/admin → 「样本上传」页上传一个 csv → 出现 path → 「数据集」新建记录 path 填该路径 → 列表点图标 → 「数据探索」页展示列统计与预览。console 无新增错误。截图留档。

### Task 5: force_update 机制 + dataset 种子小修

**Files:**
- Modify: `myapp/cli.py:122-205`（create_template 增 force_update 分支）
- Modify: `myapp/init/init-job-template.json`（dataset 条目）
- Modify: `job-template/job/dataset/build.sh`（tag）
- Test: `myapp/test_init_job_template_seeds.py`（契约测试，本任务建立，Task 10/14 扩充）

**Interfaces:**
- Consumes: 种子 JSON 顶层新键 `force_update: true`。

- [ ] **Step 1: cli.py 实现**：`create_template(..., gitpath='', image_expand=None, force_update=False, **kwargs)`；既有 `else:` 分支（184-205 行被注释的 update）实现为：`if force_update:` 更新 `job_template.describe/entrypoint/args/env/expand/images_id`（值为种子值，None→'{}'）并 `db.session.commit()`、`print('update job_template %s' % ...)`；False 时保持 add-only（现状语义不变）。Images 行 gitpath 若与种子不一致也同步。
- [ ] **Step 2: 种子/构建修正**：`init-job-template.json` dataset 条目 `--src_type` choice 数组加入 `"魔塔"`（"huggingface" 后）并顶层加 `"force_update": true`；`job-template/job/dataset/build.sh` 两处 `20240501` → `20250301`。
- [ ] **Step 3: 契约测试** `myapp/test_init_job_template_seeds.py`（读 JSON 断言）：dataset 条目含 force_update、choice 含「魔塔」；全文件 JSON 可解析、模板总数 163。运行 → PASS。
- [ ] **Step 4: DB 验证**：`myapp init` 重跑（输出应含 `update job_template dataset`）；init 前后用 **usql skill** 各查一次 job_template 表做对照：dataset 行 args 含「魔塔」、entrypoint 不变；抽查一个未置 force_update 的模板（如 pytorchjob）行未变化。

## 档 2：机器学习/深度学习

### Task 6: data-process 骨架 + cleaning 5 算子

**Files:**
- Create: `job-template/job/data-process/table_io.py`、`launcher.py`、`processors/__init__.py`、`processors/cleaning.py`
- Test: `job-template/job/data-process/tests/test_table_io.py`、`test_launcher.py`、`test_cleaning.py`

**Interfaces (Produces，Task 7-10 消费):**
```python
# table_io.py
TABLE_SUFFIXES = {'.csv', '.tsv', '.json', '.jsonl'}
def parse_input_list(values: list[str]) -> list[str]     # 展开 JSON 数组字符串/逗号/换行；空列表 ValueError
def read_table(path: str) -> pandas.DataFrame            # 按后缀；未知后缀 ValueError；不存在 FileNotFoundError
def write_table(df: pandas.DataFrame, path: str) -> None # utf-8，index=False，自动建父目录
def resolve_columns(df, columns: str | None, numeric_only: bool = False) -> list[str]
    # columns 逗号/分号分隔；None→(数值列 if numeric_only else 全部列)；缺列 ValueError 含缺失列名

# processors/__init__.py
REGISTRY: dict[str, Callable[[argparse.Namespace, list[pandas.DataFrame]], dict[str, pandas.DataFrame]]] = {}
def register(name: str) -> Callable  # 装饰器；import 各子模块完成注册
# 处理器统一契约：读 args 里的类型专属参数，返回 {相对文件名: DataFrame}；单输出用 key 'output.csv'；
# 校验失败（缺列/非法参数/输入数不对）抛 ValueError，由 launcher 退出码 1 暴露

# launcher.py
def build_parser() -> argparse.ArgumentParser  # 通用: --process_type(必填) --input(nargs='+',必填) --output(必填)
    # + 23 算子的全部类型专属参数（默认值见 spec §6.1 参数表；float/int/bool 用对应 argparse type，bool 用 str2bool）
def run(args) -> dict[str, pandas.DataFrame]   # parse_input_list → read_table×n → REGISTRY[process_type]；未知类型 ValueError
def main(argv=None) -> int                     # run → 写输出（--output 以 .csv 结尾且单结果→写该文件；否则视为目录按 key 写）→ 0；异常打印并 1
```

- [ ] **Step 1: 写失败测试**（unittest，tmp 目录构造 CSV）：
  - test_table_io.py：`test_parse_input_list_plain_json_and_comma`、`test_parse_input_list_empty_raises`、`test_read_table_unknown_suffix_raises`、`test_write_table_creates_parent_dir`、`test_resolve_columns_missing_raises`
  - test_launcher.py：`test_launcher_rejects_unknown_process_type`（run 抛 ValueError）、`test_launcher_dispatches_and_writes_output`（drop_duplicates 端到端跑 main）、`test_main_returns_nonzero_on_error`
  - test_cleaning.py（语义钉死）：`test_drop_duplicates_keep_none`（keep='none'→全重复行删除）、`test_drop_high_missing_threshold_strict`（缺失率 0.5、threshold 0.5 → 保留）、`test_drop_stablize_single_value_ratio`（全同值列 → 删）、`test_fill_missing_mean_and_constant_requires_value`（strategy=constant 无 fill_value → ValueError）、`test_outlier_detection_zscore_remove_and_clip`（[1,2,3,100] → remove 去 100；clip 收至界内）、`test_outlier_detection_flag_adds_column`
- [ ] **Step 2: 运行确认失败** `cd job-template && PYTHONPATH=job/data-process ../../.venv/bin/python -m unittest discover -s job/data-process/tests -v`
- [ ] **Step 3: 实现**（`keep` 映射 'none'→`False`；iqr 默认 threshold 1.5、zscore 默认 3——threshold 为 None 时按 method 取默认）
- [ ] **Step 4: 运行确认通过**

### Task 7: encoding 2 + stats 3 算子

**Files:**
- Create: `job-template/job/data-process/processors/encoding.py`、`processors/stats.py`
- Test: `job-template/job/data-process/tests/test_encoding.py`、`test_stats.py`

**Interfaces:** Consumes Task 6 契约（register/resolve_columns）。

- [ ] **Step 1: 失败测试**（关键语义）：
  - test_encoding.py：`test_one_hot_expands_and_drop_first`；`test_one_hot_max_categories_raises`（nunique 21 > 20 → ValueError 含列名）；`test_objective_process_hash`（FeatureHasher n_features=4 → 4 数值列 `hash_<col>_*`）；`test_objective_process_stat_freq`（'m'×2/'f'×1 → 频率替换）；`test_objective_process_stat_mean_requires_label`（stat=mean 无 label → ValueError）
  - test_stats.py：`test_calculate_metric_columns_layout`（输出列固定 dtype/count/missing/missing_rate/nunique/mean/std/min/q25/median/q75/max，行=原列）；`test_calculate_correlation_pearson_value`（完全相关两列 → 1.0）；`test_feature_importance_rf_and_iv`（data-test1.csv 前 200 行：输出含 feature/importance；metrics=iv 时二分类 iv>0）；`test_feature_importance_regression_task_auto`（label 连续 → 回归跑通）；`test_feature_importance_iv_requires_binary_label`（三分类 + iv → ValueError）
- [ ] **Step 2: 确认失败 → 实现 → 通过**（task auto：label 数值且 nunique>20 → 回归否则分类；iv 仅二分类，数值列 qcut 10 箱/类别列原值）

### Task 8: transform 7 算子

**Files:**
- Create: `job-template/job/data-process/processors/transform.py`
- Test: `job-template/job/data-process/tests/test_transform.py`

- [ ] **Step 1: 失败测试**（每算子 1-2 用例）：`test_data_tranform_dtype_and_dtype_error`（astype 失败原样上抛）、`test_data_tranform_binarize_threshold`、`test_data_tranform_boxcox_requires_positive`（含 0 → ValueError）、`test_data_tranform_function_allowlist`（'log' 可用；'os.system' → ValueError）、`test_data_tranform_moving_average_window`、`test_data_tranform_polynomial_degree`；`test_standardize_normalize_three_methods`（z_score 均值≈0、min_max∈[0,1]、max_abs∈[-1,1]）；`test_discretization_equal_width_and_freq`（bin 数=n_bins）；`test_feature_combine_expressions`（`n=a*b` → 数值积）；`test_feature_combine_bad_expression_raises`；`test_pca_components_and_whiten`；`test_dimension_reduction_chi2_requires_label_and_non_negative`；`test_hadamard_multiply_two_inputs_aligned`（a_hadamard.csv × b_hadamard.csv）；`test_hadamard_multiply_shape_mismatch_raises`、`test_hadamard_multiply_requires_two_inputs`
- [ ] **Step 2: 确认失败 → 实现 → 通过**（sklearn StandardScaler/MinMaxScaler/MaxAbsScaler/PCA/TruncatedSVD/SelectKBest(chi2)/PolynomialFeatures；feature_combine 用 `df.eval(新列 + '=' + 表达式)`；function 用 numpy allowlist dict {log,sqrt,abs,exp}）

### Task 9: reshape 6 算子

**Files:**
- Create: `job-template/job/data-process/processors/reshape.py`
- Test: `job-template/job/data-process/tests/test_reshape.py`

- [ ] **Step 1: 失败测试**：`test_union_join_data_union_concat`（a.csv+b.csv 行数相加）；`test_union_join_data_join_on_requires_on`（mode=join 无 on → ValueError）；`test_run_sql_select_from_t1`（输入 a.csv，`SELECT sum(a) AS s FROM t1` → 单值）；`test_run_sql_bad_sql_raises`；`test_sort_by_and_ascending`；`test_index_process_three_operations`；`test_data_split_row_split_writes_train_test`（返回 {'train.csv','test.csv'} 两 key，launcher 写成目录——补 `test_launcher_writes_directory_for_multiple_results`）；`test_data_split_column_split_delimiter`（split_test.csv 'a' 列 "1,2" → 两列）；`test_data_split_svd_components`；`test_sample_random_n`、`test_sample_stratified_keeps_ratio`、`test_sample_oversample_balances`、`test_sample_undersample_reduces_majority`
- [ ] **Step 2: 确认失败 → 实现 → 通过**（run_sql 用 sqlite3 内存 + `df.to_sql('t%d')`；sample over/under 用 `sklearn.utils.resample`）

### Task 10: data-process 打包 + 23 条种子 + 契约测试

**Files:**
- Create: `job-template/job/data-process/Dockerfile`、`build.sh`、`README.md`
- Modify: `myapp/init/init-job-template.json`（23 条）
- Modify: `myapp/test_init_job_template_seeds.py`（扩充）

**Interfaces:** Consumes: Task 5 的 force_update 通道。

- [ ] **Step 1: Dockerfile/build.sh/README**。Dockerfile 对齐 `job-template/job/dataset/Dockerfile` 模式：`FROM python:3.9`、aliyun pip 源、`RUN pip install pandas==2.2.3 scikit-learn==1.5.2 xgboost==2.1.4`、`COPY job/data-process/ /app/`、`ENV PYTHONPATH=/app`、`ENTRYPOINT ["python3", "launcher.py"]`。build.sh：`docker build --network=host -t ccr.ccs.tencentyun.com/cube-studio/data-process:20261215 -f job/data-process/Dockerfile .` + push 两行（同 dataset/build.sh 结构，从 job-template/ 目录执行）。README.md：23 算子参数表（引 spec §6.1）+ 每算子一行示例命令。
- [ ] **Step 2: 种子更新（一次性确定性变换）**。写临时 python 脚本（不入库）读改写 `myapp/init/init-job-template.json`，对「特征处理」组 23 条统一执行：
  - `gitpath='/job-template/job/data-process'`；`image_name='ccr.ccs.tencentyun.com/cube-studio/data-process:20261215'`；`job_template_expand['help_url']='/job-template/job/data-process'`（index 保留）；顶层 `force_update=True`。
  - `job_template_command='python3 launcher.py --process_type <TYPE>'`，TYPE 按种子键名转下划线（drop-missing→drop_high_missing、one-hot→one_hot、calculate-metric→calculate_metric、outlier-detection→outlier_detection、calculate-correlation→calculate_correlation、feature-combine→feature_combine、feature-importance→feature_importance、hadamard-multiply→hadamard_multiply、union-join-data→union_join_data、run-sql→run_sql、index-process→index_process、objective-process→objective_process、data-tranform→data_tranform、data-split→data_split、dimension-reduction→dimension_reduction、standardize-normalize→standardize_normalize、其余键名即值；修 `lunacher.py`→`launcher.py`、`python `→`python3 `）。
  - `job_template_describe` 去掉「(商业版)」/「（企业版）」标记（其余文字保留）。
  - `job_template_args = {"特征处理": {<公共参数>, <类型专属参数>}}`：公共 `--input`（type str，require 1，default 见下表，describe「输入表格文件路径，多个文件用逗号分隔」）、`--output`（type str，require 1，default `/mnt/{{creator}}/pipeline/example/feature-process/output/<TYPE>.csv`，describe「输出 CSV 路径；多输出算子（data_split 行拆分）填目录」）。专属参数按 spec §6.1 参数表机械映射：枚举→type enum + choice + default 首项；数值→int/float + default；布尔→bool + default；字符串→str；表标「必填」require=1 其余 0。`--input` default 映射（前缀 `/mnt/{{creator}}/pipeline/example/feature-process/`）：hadamard_multiply→`a_hadamard.csv,b_hadamard.csv`、union_join_data→`a.csv,b.csv`、drop_duplicates/drop_stablize→`duplicate_var.csv`、one_hot/objective_process→`str_var.csv`、data_tranform→`type_trans.csv`、index_process/run_sql→`a.csv`、其余（drop_high_missing/fill_missing/calculate_metric/calculate_correlation/feature_importance/pca/dimension_reduction/standardize_normalize/discretization/outlier_detection/sample/sort/feature_combine/data_split）→`data-test1.csv`。feature_importance/sample 的 `--label` default `y`；objective_process `--label` default `y`。
  - 变换后 `python3 -m json.tool` 校验 + 契约测试。
- [ ] **Step 3: 契约测试扩充**：对 23 个特征处理键断言：存在、force_update True、gitpath/image 为 data-process 值、command 匹配 `'python3 launcher.py --process_type %s' % TYPE[key]`、describe 不含「商业版」「企业版」、args 有「特征处理」组且含 `--input`/`--output`、表驱动断言各键专属参数名集合（drop-missing 含 `--threshold`、one-hot 含 `--columns`…）。总模板数仍 163。
- [ ] **Step 4: 全量算子测试回归**：`cd job-template && PYTHONPATH=job/data-process ../../.venv/bin/python -m unittest discover -s job/data-process/tests -v` → 全绿
- [ ] **Step 5: 镜像构建尝试**：`cd job-template && docker build --network=host -t ccr.ccs.tencentyun.com/cube-studio/data-process:20261215 -f job/data-process/Dockerfile .`；网络不可达（先直连、再挂代理 `http_proxy=http://127.0.0.1:10086`）则**如实记录**到 Task 20 汇总。成功则 `docker run --rm -v <repo>/myapp/example/pipeline/feature-process:/demo:ro <img> launcher.py --process_type drop_duplicates --input /demo/duplicate_var.csv --output /tmp/o.csv` 烟囱。
- [ ] **Step 6: DB 验证**：`myapp init` 重跑（输出含 23 条 `update job_template`）→ usql 抽查 drop-missing 行 entrypoint/args 已更新、pytorchjob 行未变。

### Task 11: ml-process 骨架 + lr/decision_tree 端到端

**Files:**
- Create: `job-template/job/ml-process/table_io.py`（与 data-process 同构实现，两镜像独立）、`launcher.py`、`metrics.py`、`algorithms/__init__.py`、`algorithms/linear.py`、`algorithms/tree.py`
- Test: `job-template/job/ml-process/tests/test_launcher.py`、`test_metrics.py`、`test_algorithms.py`

**Interfaces (Produces，Task 12-14 消费):**
```python
# algorithms/__init__.py
AlgorithmSpec = namedtuple('AlgorithmSpec', ['factory', 'task_type'])  # factory() -> 未训练 estimator
ALGORITHMS: dict[str, AlgorithmSpec] = {}
def register(name: str, task_type: str): ...  # task_type ∈ {'classification','regression','clustering','timeseries'}

# metrics.py
def classification_metrics(y_true, y_pred) -> dict   # accuracy/precision/recall/f1 + confusion_matrix(list[list[int]])
def regression_metrics(y_true, y_pred) -> dict       # mae/rmse/r2
def clustering_metrics(X, labels) -> dict            # silhouette/inertia

# launcher.py CLI（spec §6.2 契约）：--algorithm(必填,enum=ALGORITHMS keys) --mode(train|predict|evaluate|search)
#   --train_data --test_data --label --features --test_size(0.2) --model_path --metrics_path --output
#   --param_grid --order --lags --random_state
# train: 读取 → 特征/标签 → (test_size>0 划分评估) → Pipeline(ColumnTransformer: 数值 passthrough + 类别 OneHot(handle_unknown='ignore'))
#   + estimator → fit → joblib.dump({'algorithm','task_type','features','label','pipeline','label_encoder'|None,'metrics'})
#   → metrics JSON 写 --metrics_path
# predict: 载入 bundle → 预测列名 prediction → write_table(--output)
# evaluate: 载入 → --test_data(+--label) 算 metrics → --metrics_path
# search: train + GridSearchCV(pipeline, json.loads(--param_grid)) → best_params/best_score 写 metrics + best bundle 存 --model_path
# 分类标签经 LabelEncoder（存 bundle）；聚类无 label；时序（ar/arima）Task 13 单独路径
```

- [ ] **Step 1: 装依赖** `.venv/bin/python -m pip install xgboost lightgbm catboost statsmodels`（挂代理如需）→ import 自检
- [ ] **Step 2: 失败测试**：
  - test_metrics.py：`test_classification_metrics_values`、`test_regression_metrics_values`、`test_clustering_metrics_keys`
  - test_launcher.py（ml-label.csv 拷进 tmp）：`test_train_lr_writes_model_and_metrics`（--algorithm lr --label y --test_size 0.2 → metrics 含 accuracy/f1 且 >0.5；model 存在）；`test_train_decision_tree_categorical_features`（类别列走 OneHot 不报错）；`test_predict_writes_prediction_column`；`test_evaluate_metrics_path`；`test_missing_label_for_supervised_raises`（lr 无 --label → ValueError）；`test_unknown_algorithm_raises`
  - test_algorithms.py：`test_registry_contains_core_algorithms`（本任务至少 lr/decision_tree）
- [ ] **Step 3: 实现 → 确认通过**（pipeline 结构按 Interfaces；bundle dict 键名固定）

### Task 12: ml-process 监督算法族

**Files:**
- Create: `job-template/job/ml-process/algorithms/boosting.py`（lightgbm/catboost）、`neighbors.py`（knn）、`discriminant.py`（lda）；Modify: `algorithms/tree.py`（补 random_forest/random_forest_regression/gbdt/adaboost）、`algorithms/linear.py`（补 bayesian）
- Test: 扩 `test_algorithms.py`

- [ ] **Step 1: 失败测试**：`test_all_registered_algorithms_train_and_evaluate`——参数化遍历注册表（注册名=种子键名转下划线：adaboost、bayesian、decision_tree、gbdt、knn、lightgbm、lr、random_forest、random_forest_regression、lda、catboost），每个用 ml-label.csv 前 300 行 train+evaluate 断言 metrics 键存在且有限值。**注册 task_type 钉死：gbdt→classification（GradientBoostingClassifier）、random_forest_regression→regression、其余监督算法默认 classification、kmeans→clustering、ar/arima→timeseries**
- [ ] **Step 2: 实现（注册表条目，工厂一行）→ 通过**（跑全量 ml-process 测试）

### Task 13: kmeans + 时序 + search 模式

**Files:**
- Create: `job-template/job/ml-process/algorithms/timeseries.py`（ar/arima）
- Modify: `job-template/job/ml-process/algorithms/neighbors.py`（kmeans）、`launcher.py`（search 分支 + 时序路径）
- Test: `test_clustering.py`、`test_timeseries.py`、`test_search.py`

- [ ] **Step 1: 失败测试**：
  - `test_train_kmeans_metrics_silhouette`（无 label，metrics 含 silhouette/inertia，标签数=行数）
  - `test_arima_forecast_and_metrics`（ml-label.csv euribor3m 列、--order '1,1,1'：训练后对 --test_data 同列预测 → metrics 含 mae/rmse）；`test_ar_lags`（AutoReg lags=5 跑通）；`test_timeseries_requires_label_column`（无 --label → ValueError）
  - `test_search_grid_writes_best_params`（--algorithm random_forest --param_grid '{"model__n_estimators":[10,20]}' → metrics 含 best_params/best_score，best_params 在网格内）
- [ ] **Step 2: 实现 → 通过**（arima 用 statsmodels ARIMA(order=tuple)；ar 用 AutoReg；search 用 GridSearchCV 包 pipeline；时序 bundle 存 statsmodels 结果对象）

### Task 14: ml-process 打包 + 种子 + force_update 全量验证

**Files:**
- Create: `job-template/job/ml-process/Dockerfile`、`build.sh`、`README.md`
- Modify: `myapp/init/init-job-template.json`（14 条 + 新键 hyperparameter-search + sklearn + model-evaluation + ray-sklearn gitpath + 删 4 键）
- Modify: `myapp/test_init_job_template_seeds.py`

- [ ] **Step 1: Dockerfile**：同 Task 10 模式，`RUN pip install pandas==2.2.3 scikit-learn==1.5.2 xgboost==2.1.4 lightgbm==4.5.0 catboost==1.2.7 statsmodels==0.14.4 joblib==1.4.2`，镜像 `ccr.ccs.tencentyun.com/cube-studio/ml-process:20261215`。
- [ ] **Step 2: 种子变换**（临时脚本，规则同 Task 10）：
  - 14 个键（adaboost、bayesian、decision-tree、gbdt、knn、kmeans、lightgbm、lr、random-forest、random-forest-regression、arima、ar、lda、catboost）：gitpath `/job-template/job/ml-process`、image ml-process、`command='python3 launcher.py'`、describe 去商业版/企业版标记、force_update、args 组「机器学习」：`--algorithm`(enum [该键注册名])、`--mode`(enum ['train'])、`--train_data`(default `/mnt/{{creator}}/pipeline/example/sklearn/ml-label.csv`；kmeans→`ml-nolabel.csv`；ar/arima→`/mnt/{{creator}}/pipeline/example/feature-process/data-test1.csv` + `--label` default `euribor3m`（describe「时序序列所在列」）；`--label`(default y，监督算法)、`--test_size`(0.2)、`--model_path`(default `/mnt/{{creator}}/pipeline/example/ml-output/<键名>_model.joblib`)、`--metrics_path`、`--test_data`、`--output`、`--features`、`--random_state`。
  - 新键 `hyperparameter-search`：`job_template_old_names=['hyperparameter-search-ray']`、command `python3 launcher.py --mode search`、args `--mode` enum ['search']、`--algorithm` enum 全部监督算法、`--param_grid` type json default `{"model__n_estimators": [50, 100], "model__max_depth": [3, 5]}`、其余同上、describe「自动超参搜索（单机 GridSearchCV）」、force_update。
  - 删除 4 键：`hyperparameter-search-nni`、`hyperparam-search-ray`、`hyperparam-search-nni`、`kmean`。
  - `sklearn` 键：gitpath→ml-process、image→ml-process、command `python3 launcher.py`、`--algorithm` enum 全部监督+聚类算法、force_update。
  - `model-evaluation` 键：gitpath→ml-process、image、command `python3 launcher.py --mode evaluate`、args `--model_path`(require 1)、`--test_data`(require 1)、`--label`(require 1)、`--metrics_path`、force_update。
  - `ray-sklearn` 键：仅 gitpath `/job-template/job/ray-sklearn` → `/job-template/job/ray_sklearn`（无 force_update）。
  - 变换后 json.tool 校验；模板总数 163 - 4 + 1 = **160**。
- [ ] **Step 3: 契约测试扩充**：14 键断言同 Task 10 模式（表驱动断言 args `--algorithm` choice）；hyperparameter-search 存在且 old_names 断言；4 个删除键不存在；总数 160；sklearn/model-evaluation/ray-sklearn 断言。
- [ ] **Step 4: 全量回归**：ml-process + data-process 全测试 + `myapp init` 重跑（usql 抽查：hyperparameter-search 行由 hyperparameter-search-ray 改名而来、random-forest 行 image 已换、tfjob 行未变）。
- [ ] **Step 5: 镜像构建尝试**（同 Task 10 Step 5，如实记录结果）

### Task 15: TensorBoard 内部服务种子

**Files:**
- Modify: `myapp/init/init-service.json`（+1 条）
- Test: `myapp/test_init_job_template_seeds.py`（或独立 `myapp/test_init_service_seeds.py`）

- [ ] **Step 1: 种子**：`"tensorboard"`（模式对齐 ollama 条目）：`project_name 'public'`、`service_describe 'TensorBoard 训练指标可视化'`、`image_name 'tensorflow/tensorflow:2.15.0'`、`command 'tensorboard --logdir /mnt/{{creator}}/pipeline --bind_all'`、`ports '6006'`、`resource_gpu '0'`、`resource_cpu '4'`、`resource_memory '8G'`、`volume_mount 'kubeflow-user-workspace(pvc):/mnt'`、`expand {'help_url': 'https://github.com/tensorflow/tensorboard'}`。
- [ ] **Step 2: 契约测试**：init-service.json 可解析、条目数 13→14、tensorboard 字段断言 → PASS
- [ ] **Step 3: `myapp init` 重跑** + usql 断言 service 表新增 tensorboard 行

## 档 3：LLM

### Task 16: `myapp/utils/chat_media.py` 纯函数模块

**Files:**
- Create: `myapp/utils/chat_media.py`
- Test: `myapp/test_chat_media.py`

**Interfaces (Produces):**
```python
class ChatMediaNotConfigured(Exception): ...     # 消息固定格式「未配置 <asr|tts|image_to_text|aigc> 服务，请在对话场景的 service_config.<name> 中填写 url」
def fetch_media_bytes(value: str, timeout: int = 60) -> bytes
    # data URL(base64) 解码 / http(s) 下载（requests）；其它格式 ValueError
def transcribe_audio(cfg: dict, audio: str, filename: str = 'audio.wav') -> str
    # POST <cfg.url>/v1/audio/transcriptions multipart {file: (filename, bytes, 'audio/wav'), model: cfg.model|'whisper-1'} → json['text']
def synthesize_speech(cfg: dict, text: str) -> bytes
    # POST <cfg.url>/v1/audio/speech json {model: cfg.model|'tts-1', input: text, voice: cfg.voice|'alloy'} → content
def describe_image(cfg: dict, image: str, prompt: str) -> str
    # POST <cfg.url>/v1/chat/completions，messages=[{role:user, content:[{type:'text',text:prompt},{type:'image_url',image_url:{url:image}}]}]
    # model: cfg.model|'gpt-4o-mini' → choices[0].message.content
def generate_image(cfg: dict, prompt: str) -> str
    # POST <cfg.url>/v1/images/generations json {model: cfg.model|'dall-e-3', prompt, n: cfg.n|1, size: cfg.size|'1024x1024'}
    # → data[0].url 或 data[0].b64_json 转 'data:image/png;base64,...'
# 所有函数：cfg.get('url') 空 → ChatMediaNotConfigured；headers=cfg.get('headers',{})；非 2xx → RuntimeError('<服务> 服务请求失败: <status> <body前200字>')
```

- [ ] **Step 1: 失败测试** `myapp/test_chat_media.py`：本地起 `http.server.ThreadingHTTPServer`（setUp/tearDown，端口 0）实现四个 OpenAI 兼容端点（记录收到的请求体/表单）：
  - `test_transcribe_audio_posts_multipart_and_parses_text`；`test_synthesize_speech_posts_json_and_returns_bytes`
  - `test_describe_image_sends_vision_messages_and_parses_content`
  - `test_generate_image_prefers_url_and_falls_back_to_b64`
  - `test_all_four_raise_not_configured_without_url`（cfg={} → ChatMediaNotConfigured，消息含 service_config.asr）
  - `test_non_200_raises_runtime_error_with_status`
  - `test_fetch_media_bytes_data_url_and_http`
- [ ] **Step 2: 确认失败 → 实现 → 通过**（requests 直用；url 拼接 `cfg['url'].rstrip('/') + path`）

### Task 17: chat_media_mixin + view_chat 接线

**Files:**
- Create: `myapp/views/chat_media_mixin.py`
- Modify: `myapp/views/view_chat.py`（继承 mixin、choices、tips、system prompt，~40 行净增）

**Interfaces (Produces):**
```python
# chat_media_mixin.py
class ChatMediaMixin:
    def _media_config(self, chat, name: str) -> dict            # json.loads(chat.service_config).get(name) or {}
    def asr(self, chat, search_audio) -> tuple[int, str]        # (0, text) | (1, 明确错误文本)
    def tts(self, chat, search_text) -> tuple[int, str]         # (0, 'data:audio/mpeg;base64,...')——进 JSON result，必须是 data URL 字符串
    def image_to_text(self, chat, search_image) -> tuple[int, str]
    def aigc(self, chat, search_text) -> tuple[int, str]        # 返回图片 url/数据 URL
    def chatgpt_dall_e(self, chat, search_text, stream=True) -> dict
        # 完整 chat 响应 {'status':0/1,'finish':True,'message':...,'result':[{'text':...,'image':<url>}]}
```

- [ ] **Step 1: mixin 实现**：四方法内部 `try: chat_media.<函数>(self._media_config(chat, name), ...) except ChatMediaNotConfigured as e: return 1, str(e)`；`except Exception as e: logging.error(...)（系统错误 ERROR 日志）; return 1, '<服务> 调用失败: %s' % e`——两档严格区分（铁律 8）。`chatgpt_dall_e` 调 `aigc` 组响应 dict（image 放 result[0]['image']，文案「按照您的要求"…"绘制」沿用现有格式）。
- [ ] **Step 2: view_chat 接线**：`class Chat_View_Base(ChatMediaMixin, BaseMyappView)`；`service_type` choices 加 `'图文音'`；`service_config` tips 追加「图文音接口类型」示例块（asr/tts/image_to_text/aigc 四键的 url/headers/model 示例）；**system prompt 抽模块级 `build_messages(prompt_text: str, system_prompt: str) -> list[dict]`**（generate_prompt 末尾调用：无 system → `[{'role':'user',...}]` 原行为不变）。
- [ ] **Step 3: 语法与导入自检** py_compile + `from myapp.views.view_chat import Chat_View_Base`（app env 下）
- [ ] **Step 4: 单测** `myapp/test_chat_prompt.py`：`build_messages` 有/无 system_prompt 两用例 → PASS

### Task 18: ChatLog 落库 + 迁移 + 全分支收尾

**Files:**
- Create: `myapp/migrations/versions/a1c2d3e4f5a6_.py`（revision `a1c2d3e4f5a6`，down_revision `b7c4e1a9d2f3`）
- Modify: `myapp/models/model_chat.py`（answer String(5000)→Text）
- Modify: `myapp/views/view_chat.py`（恢复落库、close_chatlog、早退分支收尾）
- Test: `myapp/test_migration_a1c2d3e4f5a6.py`

**Interfaces:**
```python
# view_chat.py 模块级
def close_chatlog(chatlog_id, answer='', answer_status='', err_msg='', cost=None):
    """问答记录终态收尾（独立 session，适配流式与提前 return 场景）；行不存在时静默返回（并发删除属业务降级）"""
```

- [ ] **Step 1: 迁移失败测试**（对齐 test_migration_b7c4e1a9d2f3.py 范式，sqlite 内存）：建 `chat_log` 表 answer 为 sa.String(5000) → `run_upgrade()` → inspect 断言 answer 类型 TEXT；downgrade 恢复 String(5000)。迁移实现用 `with op.batch_alter_table('chat_log') as batch_op: batch_op.alter_column('answer', existing_type=sa.String(5000), type_=sa.Text(), existing_nullable=False)`（sqlite 兼容）。
- [ ] **Step 2: 确认失败 → 实现迁移 + 模型列改 Text → 通过**
- [ ] **Step 3: 落库与收尾接线**：①恢复 691-704 的 ChatLog 创建（answer 先空），`chatlog` 改用 `chatlog_id`（创建后即取 id，后续统一走 close_chatlog）。②`chat()` 末尾收尾块改为 `close_chatlog(chatlog_id, answer=canswar, answer_status=answer_status, err_msg=return_message, cost=耗时)`。③流式 `generate()` finish 处调 `close_chatlog(chatlog_id, answer=back_message, answer_status='成功')`。④流式 except 调 `close_chatlog(..., answer_status='失败', err_msg=str(e))`。⑤dall_e 早退分支包装 try/except 后收尾再 return。⑥aihub `aigc4` 早退分支同。⑦openai 非流式分支包 try/except Exception → `logging.error` + `return_status=1, return_message='模型服务调用失败: %s' % e` + close_chatlog 失败（与流式异常对齐，消除未捕获 500）。⑧创建处的 `db.session.rollback(); print(e)` 改为 `logging.error` 后 re-raise（铁律 5/6）。
- [ ] **Step 4: py_compile + 迁移上库**：`bash -c 'set -a; source .env.local; set +a; FLASK_APP=myapp:app PYTHONPATH=. .venv/bin/python myapp/bin/myapp db upgrade'` → 输出 `Running upgrade b7c4e1a9d2f3 -> a1c2d3e4f5a6`；usql 确认 `chat_log.answer` 列类型 text。
- [ ] **Step 5: 迁移测试运行** → PASS

### Task 19: ChatLog 视图 API + 反馈 + 菜单

**Files:**
- Create: `myapp/views/view_chatlog.py`
- Modify: `myapp/views/__init__.py`（+import）、`myapp/views/home.py`（智能对话分组 +1 菜单）

**Interfaces:**
```python
class ChatLog_Filter(MyappFilter): ...          # 非 admin 仅 username==本人
class ChatLog_ModelView_Api(MyappModelRestApi):
    datamodel = SQLAInterface(ChatLog)
    route_base = '/chatlog_modelview/api'
    base_permissions = ['can_list', 'can_show', 'can_edit', 'can_delete']
    list_columns = ['id','username','chat_id','query','answer','manual_feedback','answer_status','answer_cost','created_on']
    show_columns = list_columns + ['err_msg','changed_on']
    search_columns = ['username','chat_id','query','answer_status','manual_feedback','created_on']
    check_edit_permission / check_delete_permission → 本人或 admin（模式对齐 Dataset 视图）
    @expose_api(description="反馈问答记录", url="/feedback/<chatlog_id>", methods=["POST"])
    def feedback(self, chatlog_id): ...  # body {'manual_feedback': str}；非本人/admin 401；空反馈 400
```

- [ ] **Step 1: 实现 + 注册**（home.py 智能对话 children 追加 `{"name":'chat_log',"title":__('问答记录'),"icon":<复用 chat 菜单 svg>,"menu_type":"api","url":'/chatlog_modelview/api/'}`）
- [ ] **Step 2: py_compile + 导入自检 + 起后端** 后端日志无注册错误
- [ ] **Step 3: dev 集成**：建两条不同 username 的 ChatLog → admin 能看两条、普通用户只见本人；feedback 写入 manual_feedback；非本人 401（test_request_context 或浏览器均可）

### Task 20: 档 3 集成验证 + 全量回归 + 记档

**Files:**
- Create: `tests/phase1_chat_check.py`
- Modify: `MEMORY.md`（文末追加）

- [ ] **Step 1: 集成脚本** `tests/phase1_chat_check.py`（app context + test_request_context + g.user=admin）：
  1. 建/取 Chat(name='phase1-mm', service_type='图文音', service_config='{}', prompt='{{query}}', session_num='0', owner='*') → `Chat_View_Api().chat('phase1-mm', args={'search_audio':'data:audio/wav;base64,AAAA'})` → 断言 status==1 且 message 含「未配置 asr」、返回 dict 而非抛出。
  2. 同 chat 传 `search_image` data URL + search_text → message 含「未配置 image_to_text」。
  3. service_config 塞 `{"llm_url":"http://127.0.0.1:1/v1/","stream":"false"}` 的 openai chat → 返回 status 1「模型服务调用失败」且无未捕获异常。
  4. ChatLog 断言：每次调用各留 1 行，answer_status ∈ {'成功','失败'}、失败行 err_msg 非空——**无 created 悬挂行**。
  5. `ChatLog_ModelView_Api().feedback(id, ...)` 写入成功；g.user 切普通用户后另一 username 行不可见。
- [ ] **Step 2: 运行** → 全 PASS（失败即修，根因不清不改动）
- [ ] **Step 3: 全量回归**：
  - `bash -c 'set -a; source .env.local; set +a; .venv/bin/python -m unittest myapp.test_create_db myapp.test_migration_b7c4e1a9d2f3 myapp.test_migration_a1c2d3e4f5a6 myapp.test_dataset_files myapp.test_sqllab_query_exec myapp.test_chat_media myapp.test_chat_prompt myapp.test_init_job_template_seeds -v'` → 全绿
  - data-process / ml-process 算子全量测试 → 全绿
  - `python3 -I docs/功能核查/scripts/test_merge_init_seeds.py -v` 等四套既有脚本 → 不回归
  - `bash tests/run_sh_test.sh`（如可独立运行）→ 通过；不可运行则记录原因
- [ ] **Step 4: MEMORY.md 文末追加**（不改既有行）：①前端 bundle 重建入库待 WIP 提交后执行（npm ci && npm run build + distChat 备份恢复 + git add -f，见 run.sh build_frontends）；②4 个重复模板 DB 残留行与清理的外键风险；③两个算子镜像未 push、构建尝试结果；④presto/hive 驱动安装情况；⑤Redis MISCONF 对 chat 历史缓存的影响范围。
- [ ] **Step 5: 汇总报告**：三档验收结果（含失败项如实）、改动文件清单、给用户的提交建议（分档分 commit 的建议切分）。

## Self-Review 记录

- Spec 覆盖：§5.1→Task 1/2/4；§5.2→Task 1/2/4；§5.3→Task 3；§5.4→Task 5；§6.1→Task 6-10；§6.2→Task 11-14；§6.3→Task 15；§6.4→Task 5（机制）+10/14（使用与 DB 验证）；§7.1→Task 16/17（含 Q2 dall_e）；§7.2→Task 18/19；§7.3→Task 17；§8 验证表→各任务 Step + Task 20 汇总。无缺口。
- 类型一致性：dataset_files/视图签名、processors REGISTRY 契约、ALGORITHMS 注册名（种子键名转下划线）在 Task 11/12/14 一致；close_chatlog 签名 Task 18 定义、Task 20 使用一致。
- Review Focus 五条均有归属测试。
- 比例：spec ~280 行，本计划以签名/测试名/规则表为主，无函数体转写。
