# 数据集域 批次 A 设计（D4 / D10 / D5 / D2）

> 日期：2026-12-23。依据：`docs/功能核查/11-缺口需求设计/01-数据集.md`（已用户逐条确认的需求设计）。
> 批次划分（用户已确认方案 1）：D4+D10+D5+D2 打包本计划（全部为算子种子/后端项，不碰 frontend WIP）；D8、D1 后续各自独立计划；D9 待 LabelStudio 实例决策；D3（达梦）、D6/D7/D11 已裁决不翻案。

## 1. 意图与背景

Phase 1 已完成数据集主链路（上传/explore/preview 真实化/sqllab 真实执行）。本批次补齐数据集域剩余缺口中**当前环境可实现**的四项，使该域除环境受限项（D3/D9）外全部收口。四项均为 11-系列设计中已确认的目标行为，本设计将其落到实现层（文件/接口/数据结构/测试）。

## 2. 目标 / 非目标 / 反目标

**目标**

- D4：model-download 种子 `--from` 增补「魔塔」——launcher 已支持（`model_download/launcher.py:188` modelscope/魔塔分支），缺的只是种子 choice。
- D10：data-tranform 算子补 dct 变换（`scipy.fft.dct`，类型 1-4 + 正/逆）——种子 describe 已宣称 dct 但实现与 choice 均缺。
- D5：datax-import 种子真实化（对齐 data-process 复活范式：force_update + args 参数化 + datax 镜像 + 去商业版标记），并修复 start.py 渲染逻辑中阻断了「渲染出合法 job json」的三个缺陷。
- D2：sqllab 远程 kill 三引擎真实现（mysql/pg/clickhouse），闭合异步任务「提交→运行→终止→查看」生命周期。

**非目标（本批次不做）**

- D8/D1/D9/D3 及条件/占位项（D6/D7/D11）。
- datax/model_download 镜像构建推远程仓库（部署动作，需仓库凭证，Phase 1 同款边界）。
- pg/clickhouse 的真实 kill 集成验证（本机无实例——写真实现，逻辑级单测验证；mysql 走真实长查询终止验收）。
- 前端任何改动（批次 A 刻意全部落在后端/算子/种子，避开 frontend WIP 冲突区）。

**反目标**

- 假成功/静默降级（不支持远程终止的引擎必须显式返回文案，不许空转或 500）。
- 为过测试改参数凑数、破坏既有 sqllab 测试（`test_sqllab_query_exec.py` 的 `execute_query` 契约保持）。

## 3. 约束

- 工程铁律全量适用；`execute_query` 是 Phase 1 建立的统一执行入口且有测试锁定，**签名与返回语义不变**，新增函数而非改签名。
- 工作树存在跨会话未提交 WIP（frontend/migrations/views 等）：本批次**不触碰**这些文件的 WIP 行；新增/修改的文件与 WIP 文件不重叠（已核对：批次 A 改动面为 `init-job-template.json`、`job-template/job/{datax,data-process,model_download}`、`myapp/utils/sqllab/`、`myapp/tests/`、`myapp/views/view_sqllab.py`——均不在 M 清单内，view_sqllab.py 亦无 WIP 修改）。
- 种子 add-only 语义：存量 DB 行不随 JSON 变化，显式更新走条目级 `force_update: true`（`cli.py:187` 刷新路径）。
- 单文件 ≤1000 行；测试 unittest 风格；算子单测在 job-template 目录下跑（`PYTHONPATH` 指向算子目录）。

## 4. Approaches

**批次打包**（用户已选）：四项一个计划，共享种子契约测试文件与 TDD 节奏；替代方案（逐项立项/整域打包）已在前一轮对话否决（开销不成比例/计划失控）。

各实现取舍见下，关键分歧点与选择：

| 分歧点 | 选择 | 理由 |
|---|---|---|
| D2 引擎标识存储：新列 vs expand JSON | **expand JSON**（`sqlab_query.expand` 已有 Text 字段） | 标识是瞬态执行数据非一等查询字段；不加迁移风险 |
| D2 execute_query 改签名 vs 新函数 | **新增 `run_query_with_ident` / `kill_query`** | Phase 1 测试锁定的契约不动，blast radius 最小 |
| D5 渲染逻辑位置：start.py 内联 vs 提取纯函数 | **提取 `render_job_config()` 纯函数** | 现状顶层 `open('to-csv.json')` 使模块不可 import（不可测）；提取后单测直接覆盖渲染正确性 |
| D10 dct 参数：复用既有平铺参数 vs 分组 | **平铺**（--dct_type/--inverse/--norm） | 对齐 --window/--degree/--func 既有模式 |

## 5. 实现设计

### 5.1 D4 — model-download 魔塔下拉

改动仅一处：`myapp/init/init-job-template.json` 的 `model-download` 条目：
- `--from` choice：`["模型管理","推理服务","huggingface","魔塔"]`；
- 条目顶层增 `"force_update": true`（刷新存量行）。

**测试**：`myapp/tests/admin/test_init_job_template_seeds.py` 增断言：model-download 的 `--from` choice 恰为四项且含「魔塔」、`force_update` 为 true。

**验收**：契约测试通过；种子 JSON 语法合法（契约测试整体加载已覆盖）。

### 5.2 D10 — data-tranform 增 dct

**算子**（`job-template/job/data-process/`）：
- `processors/transform.py` 的 `data_tranform` 增 `dct` 分支：`scipy.fft.dct(df[col], type=dct_type, norm=norm)` / 逆变换 `scipy.fft.idct(...)`；非数值列 raise ValueError（对齐既有方法行为）；`--method` 校验消息（63 行）加入 dct。
- `launcher.py` 的 data_tranform 参数注册增 `--dct_type`（enum 1-4，默认 2）、`--inverse`（bool，默认 false）、`--norm`（enum None/ortho，默认 ortho——正逆一致才可往返）。
- scipy 依赖已在（.venv 1.17.1；镜像 Dockerfile 已含 scipy.stats 使用面）。

**种子**：`data-tranform` 条目 `--method` choice 增 `"dct"`；新增 `--dct_type/--inverse/--norm` 三参数（对齐平铺模式，label/中文 describe）；确认/补 `force_update: true`。

**测试**：`job/data-process/tests/test_transform.py` 增用例：dct 正变换数值断言、正逆 roundtrip 还原、type 1-4 各可执行、非数值列报错。种子契约测试 `FEATURE_PROCESS_EXTRA_ARGS['data-tranform']` 增三个参数名。

**验收**：算子单测过（`PYTHONPATH=job/data-process` discover）；契约测试过。

### 5.3 D5 — datax-import 真实化

**现状三缺陷**（全部阻断「渲染出合法 job json」，修复属于本项内核而非夹带）：
1. `start.py:45` `args.databasen` 笔误——database 含 `?` 时 AttributeError；
2. `start.py:47` `config.replace('COLUMNS', str(columns))`——python list 的 str() 产生单引号，**产物不是合法 JSON**；
3. `--query_sql` 在 argparse 已定义但模板无占位、未接线（且 `?useUnicode=true&characterEncoding=utf8` 后缀被无条件拼在所有引擎的 jdbcUrl 上——MySQL 专用语法）。

**start.py 重构**（`job-template/job/datax/start.py`，≤100 行量级）：
- 提取纯函数 `render_job_config(db_type, host, database, table, columns, query_sql, username, password, save_path) -> str`：读 `to-csv.json` 模板做替换；顶层 `open()` 移入函数（模块可 import）；列与 header 渲染用 `json.dumps`（缺陷 2）。
- querySql 模式：`query_sql` 提供时 reader 用 `querySql` 替代 table+column（DataX 关系型 reader 标准能力）；两者都缺时 ValueError。
- jdbcUrl 后缀按 db_type 决定（mysql 拼、其余不拼）；`databasen` 笔误修复。
- `__main__` 保护：argparse 与执行留在 main 块。

**种子**（`datax-import` 条目）：
- `force_update: true`；`image_name` → `ccr.ccs.tencentyun.com/cube-studio/datax:20240501`（沿用 build.sh 现产物 tag，与 datax 条目一致）；describe 去「(商业版)」；expand 去 `enterprise: true`；gitpath 保持 `/job-template/job/datax`（非悬空）。
- `job_template_args` 参数化（组名「数据导入」）：`--db_type`（enum: mysql/postgresql/clickhouse）、`--host`、`--database`、`--table`、`--query_sql`（二选一提示写进 describe）、`--columns`（逗号分隔）、`--username`、`--password`、`--save_path`（默认对齐 `/mnt/{{creator}}/pipeline/example/` 风格）。

**测试**：
- 新建 `job-template/job/datax/tests/test_render.py`：渲染产物 `json.loads` 合法（直抓缺陷 2）；占位符替换正确；querySql 模式分支；mysql/非 mysql 后缀差异；query_sql 与 table 均缺报错；`to-csv.json` 里占位符与函数参数一一对应（防漂移）。
- 种子契约测试增 datax-import 断言：force_update、args 非空、describe 无「商业版/企业版」、image 非通用 python:3.9、gitpath 非悬空。

**验收**：上述测试全过（渲染层验证到「合法 job json」；datax.py 引擎执行需镜像与目标库，不在本环境——记档为部署期验证）。

### 5.4 D2 — sqllab 远程 kill

**链路**（现状：`view_sqllab.py:199` stop 路由已接 `check_task_engine` → `Base_Impl.stop` 空壳 `base_impl.py:200`；前端 `stopIndxTask` 已在调用）：

**query_exec.py 新增两函数**（`execute_query` 契约不动）：

```
run_query_with_ident(engine_label, engine_uri, sql, on_ident=None) -> DataFrame
```
- `with engine.connect() as conn:` 显式单连接包裹；
- ident 获取与**即时上报**：mysql 在执行连接上先 `SELECT CONNECTION_ID()`、postgres 先 `SELECT pg_backend_pid()`，拿到后**立即回调 `on_ident(ident_dict)`**——stop 要在查询执行期间定位标识，而 mysql/pg 的标识只在连接建立后才可知，返回时再写库对 kill 无用（builder check Q1 修正：持久化时机经回调前移，query_exec 不引入 db 会话，handle_task 传入写库闭包）；
- 返回 DataFrame（ident 已经回调消费）。

```
kill_query(engine_label, engine_uri, task_ctx) -> kill 说明 dict
```
- mysql：新连接执行 `KILL QUERY <conn_id>`；postgres：`SELECT pg_cancel_backend(<pid>)`（ident 从任务 expand 读）；
- clickhouse（用户已裁决 2026-12-23：文本匹配）：`KILL QUERY WHERE user='<连接用户>' AND query LIKE '<qsql>%' AND query_start_time > '<任务 start_time>'`——native 驱动无 query_id 转发通道（`drivers/native/connector.py` 的 `execute_kwargs` 仅透传 settings/external_tables/types_check，实测确认），ch 分支从 task_ctx（qsql/用户/start_time）构造 kill SQL，不走 expand ident；时间窗排除任务开始前已在跑的旧查询；误杀窗口（同用户同前缀且任务 start_time 之后启动的并发查询）记档为已知边界；
- hive/presto/impala：**业务降级**——返回明确文案「该引擎暂不支持远程终止」（不 raise 500、不假成功）；
- 未知引擎：RuntimeError（系统错误上抛）。

**handle_task 改造**（`base_impl.py:42`）：
- 写 ident 闭包：执行前构造（在该任务的 nullpool session 上 merge `q.expand['engine_query_ident']` 并 commit），传给 `on_ident`（ch 无 ident，不触发回调）；
- **执行前状态守卫**（builder check Q4 修正：排队中 INIT 任务被取消后不再执行）：调 `run_query_with_ident` 前先 `dbsession.rollback()` 重查 status，已终态（success/failure）则跳过执行直接返回；
- except 分支竞态处理：重读任务（先 `dbsession.rollback()` 再重查，规避独立 session 快照旧值坑），若 expand 带 `stopped_by` 标记（stop 已处理），终态保持、err_msg 保持「查询被用户远程终止」不被覆盖；否则照旧标 failure。

**Base_Impl.stop 实现**（`base_impl.py:200`）：
- 读任务（独立 session）：不存在 → RuntimeError；
- 权限：`q.username == g.user.username or g.user.is_admin()`，否则 err_msg「no permission」（业务错误文案，sqllab 是 API 返回 JSON 非 flash/redirect）；
- 可终止状态（builder check Q4 修正）：
  - `status == 'running'`：读 expand ident（缺 ident 的存量任务 → 明确错误「该任务无引擎侧查询标识，无法终止」——记录在 kill 引入前提交的任务；ch 走 task_ctx 文本匹配无此要求）→ `kill_query` → 成功后标终态、end_time 更新、commit；
  - `status == 'INIT'`（排队中，celery 尚未执行）：**直接标终态不 kill**（handle_task 执行前守卫保证不再执行）——修正原设计「仅 running 可终止」的语义空档（原语义下排队任务点终止会返回「任务已结束」的事实错误文案）；
  - 其余终态：返回「任务已结束，无需终止」。
- **终态值（用户已裁决 2026-12-23：failure + 终止文案）**：stop 成功后 `status='failure'`、`err_msg='查询被用户远程终止'`（INIT 取消为「任务在排队中被用户终止」）、expand 记 `stopped_by: <username>` 作竞态屏障。前端 DataSearch.tsx:350 轮询只认 success/failure（实测确认），此选择使前端零改动、点终止后页面立刻收敛；终止与系统失败在 status 值上同值，区分靠 err_msg 文案与 expand 标记。

**测试**：
- `myapp/tests/utils/test_sqllab_kill.py`（新）：
  - `run_query_with_ident`：mock engine/connect 断言 mysql/pg 执行了标识查询、`on_ident` 在查询执行前被回调且收到标识（对齐 `myapp/tests/utils/test_sqllab_query_exec.py` 的 mock 模式；注意该测试文件已迁移至 myapp/tests/utils/）；
  - `kill_query`：mock 连接断言各引擎 kill SQL 构造正确（ch 断言 `KILL QUERY WHERE user=... AND query LIKE ... AND query_start_time > ...` 文本匹配形态）、不支持引擎返回降级文案、未知引擎 raise；
  - `stop` 流程：sqlite 内存库建 Sqllab_Query（对齐 phase1_env 先例）+ mock query_exec——权限拒绝/终态拒绝/INIT 排队取消（直接标终态不调 kill）/running 任务 kill 成功转 `failure`+「查询被用户远程终止」文案/kill 系统错误上抛不吞；
  - handle_task 竞态：mock execute 抛「查询被中断」且任务 expand 带 stopped_by 标记 → 终态与终止文案保持，不被覆盖为系统 failure；INIT 取消后 handle_task 不执行查询。
- 真实验收（本机 MySQL）：长查询（`SELECT SLEEP(...)` 或大表扫描）提交 async → stop → 任务状态转 failure 且 err_msg 为终止文案；INIT 态提交后立即 stop → 任务不再执行。pg 真实实例无——记档（逻辑级单测已覆盖 SQL 构造与状态机）；ch 文本匹配为逻辑级验证（同 pg 口径）。

## 6. 决策记录（my calls，含 builder check 修正）

| 决策 | 理由 |
|---|---|
| D2 标识存 expand JSON 而非新列 | 瞬态数据、免 alembic 迁移；stop/handle_task 两端同模块解析 |
| D2 ident 持久化时机：`on_ident` 回调（Q1 修正） | mysql/pg 标识只在连接建立后才可知，返回时写库对 kill 无用；回调前移持久化，query_exec 不引入 db 会话 |
| D2 INIT 排队态支持取消（Q4 修正） | 原「仅 running 可终止」对排队任务返回「任务已结束」是事实错误文案；取消语义正确且实现代价小（stop 标终态 + handle_task 执行前守卫） |
| D5 渲染缺陷修复纳入本项 | 「args 参数化、模板能渲染出合法 job json」是已确认需求设计的验收内核，三个缺陷全部阻断该验收 |
| D5 保留 `datax`（-f 模式）与 `datax-import`（参数化模式）双种子 | 两种使用形态并存（用户自带 job.json vs 参数化渲染），非冗余入口 |
| D5 querySql 模式下 columns 未填 → header 渲染空数组 | DataX txtfilewriter header 接受空数组；渲染测试锁定该行为 |
| D10 `--norm` 默认 ortho | 正逆变换 norm 一致才可往返还原；ortho 是数值稳定的标准选择 |
| 集成验收仅 mysql 真实跑 | 本机唯一可连引擎（pg/ch 无实例，.env.local 无其连接信息）；铁律 12——不猜环境 |

| D2 ch kill 机制：文本匹配（用户裁决 2026-12-23） | native 驱动无 query_id 通道（实测）；文本匹配保住三引擎真实现承诺，误杀窗口（同用户同前缀并发）经 start_time 时间窗收窄并记档 |
| D2 终止终态：failure + 终止文案 + expand stopped_by 屏障（用户裁决 2026-12-23） | 前端轮询只认 success/failure（实测），failure 使前端零改动立刻收敛；终止/失败区分靠 err_msg 与 expand 标记 |

## 7. 遗留给计划

- launcher.py 的 data_tranform 参数注册细节（注册结构在实现时对齐源码形态，本设计只锁参数集合）。
- datax-import 种子各参数的 default/placeholder 具体值（渲染函数参数名已定，值按 `/mnt/{{creator}}/...` 惯例填）。
- 真实 kill 验收脚本放根级 `tests/`（对齐 phase1 集成检查脚本模式）。
