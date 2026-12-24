# 数据集域 批次 A 实现计划（D4 / D10 / D5 / D2）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 实现数据集域批次 A 四项缺口：model-download 魔塔下拉（D4）、data-tranform dct 变换（D10）、datax-import 种子真实化（D5）、sqllab 远程 kill 三引擎（D2）。

**Architecture:** 三层改动面——种子 JSON（`init-job-template.json` 条目级 force_update 刷新）、job-template 算子（datax 渲染函数结构化改写、data-process dct 分支）、myapp sqllab 后端（query_exec 两新函数 + handle_task 竞态屏障 + Base_Impl.stop）。每任务一个 TDD 循环。

**Tech Stack:** Python 3.11 + unittest、SQLAlchemy 1.4.x（pymysql/psycopg2/clickhouse_sqlalchemy 已装）、scipy.fft（1.17.1）、DataX job json（结构化渲染）。

**Spec:** `docs/superpowers/specs/2026-12-23-dataset-batch-a-design.md`（已用户批准；本计划从其论证）

## Global Constraints

- `execute_query` 的签名与返回语义不变（Phase 1 测试 `myapp/tests/utils/test_sqllab_query_exec.py` 锁定）；D2 一律新增函数。
- 种子 add-only：存量 DB 行只在条目 `force_update: true` 时被刷新（`myapp/cli.py:187`）；契约测试锁定 `myapp/tests/admin/test_init_job_template_seeds.py`。
- 种子参数 schema：`type` ∈ {int,bool,str,text,enum,float,multiple,dict,list,file,json}；enum 的 `default` 必须等于 `choice[0]`（`test_controlled_seed_args_schema_shapes` 会咬）；bool 的 `choice` 为空列表。
- 不碰工作树 WIP 文件（M 状态：run.sh、myapp/config.py、myapp/views/home.py、frontend/*、migrations 等——批次 A 改动面与其零重叠，commit 只 add 本任务产出文件）。
- 单代码文件 ≤1000 行；SQLAlchemy 必须 1.4.x（不装新依赖）。
- commit 消息：中文 Conventional Commits（`feat:`/`fix:`），结尾 `Co-Authored-By: Claude Code <noreply@anthropic.com>`。
- 测试命令（全部用仓库 `.venv`）：
  - 契约：`.venv/bin/python myapp/tests/admin/test_init_job_template_seeds.py`
  - data-process：`cd job-template && PYTHONPATH=job/data-process ../.venv/bin/python -m unittest discover -s job/data-process/tests`
  - datax：`cd job-template && PYTHONPATH=job/datax ../.venv/bin/python -m unittest discover -s job/datax/tests`
  - kill 单测：`.venv/bin/python myapp/tests/utils/test_sqllab_kill.py`
  - 集成：`bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/sqllab_kill_check.py'`

## Review Focus

1. **datax 渲染产物非法 JSON**（现状 `str(columns)` 单引号）→ Task 4：渲染产物 `json.loads` 断言 + 无占位符残留断言。
2. **stop 标终态后被 handle_task 异常分支覆盖成系统 failure** → Task 7 用例 3：stopped_by 标记保持终止文案。
3. **INIT 排队任务被取消后仍被执行** → Task 7 用例 2：执行前状态守卫跳过查询。
4. **任意用户可 stop 他人查询**（现状无权限检查）→ Task 8：非本人非 admin 返回 `no permission`。
5. **种子 enum default ≠ choice[0]**（schema 契约违约）→ Task 3/5：契约断言锁定 choice 与 default 形态。

---

### Task 1: D4 — model-download 种子增「魔塔」

**Files:**
- Modify: `myapp/init/init-job-template.json`（model-download 条目，约 2142 行起）
- Test: `myapp/tests/admin/test_init_job_template_seeds.py`

**Interfaces:**
- Produces: 种子 `model-download` 条目 `--from` choice 含「魔塔」、`force_update: true`（后续无任务依赖）。

- [ ] **Step 1: 写失败测试**（`JobTemplateSeedsTest` 类内新增）

```python
    def test_model_download_seed_from_choices_and_force_update(self):
        entry = self.seeds['model-download']
        self.assertTrue(entry.get('force_update'))
        choice = entry['job_template_args']['模型导入']['--from']['choice']
        self.assertEqual(choice, ['模型管理', '推理服务', 'huggingface', '魔塔'])
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv/bin/python myapp/tests/admin/test_init_job_template_seeds.py`
Expected: FAIL（choice 为三项、无 force_update）

- [ ] **Step 3: Edit 种子 JSON（两处）**

锚点 1（条目头，插入 force_update 行）：
```
  "model-download": {
    "project_name": "数据导入导出",
```
→
```
  "model-download": {
    "force_update": true,
    "project_name": "数据导入导出",
```

锚点 2（choice 增魔塔；锚定用 default 行保证唯一）：
```
            "模型管理",
            "推理服务",
            "huggingface"
          ],
          "range": "",
          "default": "模型管理",
```
→
```
            "模型管理",
            "推理服务",
            "huggingface",
            "魔塔"
          ],
          "range": "",
          "default": "模型管理",
```

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv/bin/python myapp/tests/admin/test_init_job_template_seeds.py`
Expected: PASS（含既有全部用例——种子总数 161 不变）

- [ ] **Step 5: Commit**

```bash
git add myapp/init/init-job-template.json myapp/tests/admin/test_init_job_template_seeds.py
git commit -m "feat: model-download 种子 --from 增补魔塔来源(D4)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 2: D10 — data-process 算子 dct 分支

**Files:**
- Modify: `job-template/job/data-process/processors/transform.py`（data_tranform 函数，18-66 行）
- Modify: `job-template/job/data-process/launcher.py`（add_process_args，57 行后）
- Test: `job-template/job/data-process/tests/test_transform.py`

**Interfaces:**
- Consumes: `run_processor`/`_args` 测试 helper（既有）。
- Produces: `data_tranform` 支持 `method='dct'`，消费 kwargs `dct_type`（int 1-4，缺省 2）、`inverse`（bool，缺省 False）、`norm`（'ortho'/'none'，缺省 'ortho'）；launcher argparse 注册 `--dct_type/--inverse/--norm`。

- [ ] **Step 1: 写失败测试**（`DataTranformTest` 类内新增）

```python
    def test_data_tranform_dct_forward_roundtrip_and_types(self):
        from scipy.fft import dct, idct
        df = pd.DataFrame({'v': [1.0, 2.0, 3.0, 4.0]})
        out = run_processor('data_tranform', df, method='dct', columns='v')
        expected = dct(df['v'], type=2, norm='ortho')
        self.assertAlmostEqual(list(out['v'])[0], expected[0])
        # 正逆 roundtrip 还原
        back = run_processor('data_tranform', out, method='dct', columns='v', inverse=True)
        for got, want in zip(back['v'], df['v']):
            self.assertAlmostEqual(got, want)
        # type 1-4 均可执行
        for t in (1, 2, 3, 4):
            run_processor('data_tranform', df, method='dct', columns='v', dct_type=t)

    def test_data_tranform_dct_rejects_non_numeric(self):
        df = pd.DataFrame({'s': ['x', 'y']})
        with self.assertRaises(ValueError):
            run_processor('data_tranform', df, method='dct', columns='s')
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd job-template && PYTHONPATH=job/data-process ../.venv/bin/python -m unittest discover -s job/data-process/tests`
Expected: FAIL（method 校验拒绝 dct）

- [ ] **Step 3: 实现**

transform.py：`data_tranform` 增 `dct` 分支（scipy.fft 按 stats 既有 import 方式补 import）：
- `dct_type = args.dct_type if args.dct_type is not None else 2`；`norm = None if args.norm == 'none' else 'ortho'`
- 每列先 `pd.to_numeric` 校验（失败 raise ValueError），再 `df[col] = op(df[col].astype(float), type=dct_type, norm=norm)`，`op` = `scipy.fft.idct if args.inverse else scipy.fft.dct`
- 63 行 method 校验消息：`'--method 只支持 boxcox/binarize/dtype/function/ma/polynomial/dct，当前: %s'`

launcher.py `add_process_args` 增（对齐 `--window/--degree` 平铺模式）：
```python
    parser.add_argument('--dct_type', type=int, default=None)
    parser.add_argument('--inverse', type=str2bool, nargs='?', const=True, default=False)
    parser.add_argument('--norm', type=str, default=None)
```

- [ ] **Step 4: 跑测试确认通过**

Run: 同 Step 2 命令。
Expected: PASS（含既有用例）

- [ ] **Step 5: Commit**

```bash
git add job-template/job/data-process/processors/transform.py job-template/job/data-process/launcher.py job-template/job/data-process/tests/test_transform.py
git commit -m "feat: data-tranform 算子增 dct 变换(scipy.fft type1-4 正逆, D10)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 3: D10 — data-tranform 种子增 dct 参数

**Files:**
- Modify: `myapp/init/init-job-template.json`（data-tranform 条目，约 1369 行起）
- Test: `myapp/tests/admin/test_init_job_template_seeds.py`

**Interfaces:**
- Produces: 种子 `data-tranform` 的 `--method` choice 含 `dct`、新增 `--dct_type/--inverse/--norm` 参数（与 Task 2 launcher 参数同名对应）。

- [ ] **Step 1: 写失败测试**

`FEATURE_PROCESS_EXTRA_ARGS['data-tranform']` 的集合改为：
```python
    'data-tranform': {'--method', '--columns', '--dtype', '--func', '--threshold', '--window', '--degree', '--dct_type', '--inverse', '--norm'},
```
`JobTemplateSeedsTest` 类内新增：
```python
    def test_data_tranform_seed_dct_method(self):
        entry = self.seeds['data-tranform']
        group = entry['job_template_args']['特征处理']
        self.assertIn('dct', group['--method']['choice'])
        self.assertEqual(group['--dct_type']['choice'], ['1', '2', '3', '4'])
        self.assertEqual(group['--dct_type']['default'], '2')
        self.assertEqual(group['--inverse']['type'], 'bool')
        self.assertEqual(group['--inverse']['default'], False)
        self.assertEqual(group['--norm']['choice'], ['ortho', 'none'])
        self.assertEqual(group['--norm']['default'], 'ortho')
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv/bin/python myapp/tests/admin/test_init_job_template_seeds.py`
Expected: FAIL（专属参数集合不含三个新参数）

- [ ] **Step 3: Edit 种子 JSON（两处）**

锚点 1（method choice 增 dct；用 boxcox 上文保证唯一）：
```
          "choice": [
            "boxcox",
            "binarize",
            "dtype",
            "function",
            "ma",
            "polynomial"
          ],
```
→
```
          "choice": [
            "boxcox",
            "binarize",
            "dtype",
            "function",
            "ma",
            "polynomial",
            "dct"
          ],
```

锚点 2（data-tranform 条目内 `--degree` 参数块之后新增三个参数块——实现者按条目内 `--degree` 块结尾定位，插入在整个参数组内）：
```json
        "--dct_type": {
          "type": "str",
          "item_type": "str",
          "label": "DCT变换类型",
          "require": 0,
          "choice": [
            "1",
            "2",
            "3",
            "4"
          ],
          "range": "",
          "default": "2",
          "placeholder": "",
          "describe": "DCT 变换类型（scipy type 1-4），默认 2",
          "editable": 1
        },
        "--inverse": {
          "type": "bool",
          "item_type": "bool",
          "label": "逆变换",
          "require": 0,
          "choice": [],
          "range": "",
          "default": false,
          "placeholder": "",
          "describe": "true 时执行逆 DCT（idct），正逆同 type/norm 才可往返还原",
          "editable": 1
        },
        "--norm": {
          "type": "str",
          "item_type": "str",
          "label": "归一化模式",
          "require": 0,
          "choice": [
            "ortho",
            "none"
          ],
          "range": "",
          "default": "ortho",
          "placeholder": "",
          "describe": "归一化模式（ortho/none），正逆一致才可往返还原",
          "editable": 1
        },
```

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv/bin/python myapp/tests/admin/test_init_job_template_seeds.py`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add myapp/init/init-job-template.json myapp/tests/admin/test_init_job_template_seeds.py
git commit -m "feat: data-tranform 种子 method 增 dct 与三个参数(D10)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 4: D5 — datax 渲染函数提取与三缺陷修复

**Files:**
- Modify: `job-template/job/datax/start.py`（全文件重构）
- Create: `job-template/job/datax/tests/test_render.py`

**Interfaces:**
- Produces: `render_job_config(db_type, host, database, table, columns, query_sql, username, password, save_path) -> str`——读 `to-csv.json`（路径按 `__file__` 锚定）→ `json.loads` → 结构化改写 → `json.dumps` 返回合法 job json 字符串。`columns` 为 `list[str]`（可空）；`query_sql` 提供时走 querySql 模式（reader 删 table/column、增 querySql；jdbcUrl 保留）。

- [ ] **Step 1: 写失败测试**（新建 `test_render.py`，importlib 按路径装载 start.py——同 `test_sqllab_query_exec.py` 模式，避免 start 模块名进 sys.path）

```python
import importlib.util
import json
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE_PATH = os.path.join(HERE, '..', 'start.py')

PLACEHOLDERS = ['READER', 'USERNAME', 'PASSWORD', 'HOST', 'DATABASE', 'TABLE', 'COLUMNS', 'OUTDIR', 'OUTNAME']


def load_module():
    spec = importlib.util.spec_from_file_location('datax_start', MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RenderJobConfigTest(unittest.TestCase):
    def setUp(self):
        self.m = load_module()
        self.render = self.m.render_job_config

    def test_mysql_full_args_render_valid_json(self):
        out = self.render('mysql', 'h:3306', 'db', 'train', ['a', 'b'], '', 'u', 'p',
                          '/mnt/admin/pipeline/example/data.csv')
        job = json.loads(out)  # 现状 str(columns) 单引号会在此抛 JSONDecodeError
        content = job['job']['content'][0]
        reader, writer = content['reader'], content['writer']
        self.assertEqual(reader['name'], 'mysqlreader')
        self.assertEqual(reader['parameter']['username'], 'u')
        self.assertEqual(reader['parameter']['connection'][0]['table'], ['train'])
        self.assertEqual(reader['parameter']['connection'][0]['jdbcUrl'],
                         'jdbc:mysql://h:3306/db?useUnicode=true&characterEncoding=utf8')
        self.assertEqual(reader['parameter']['column'], ['a', 'b'])
        self.assertEqual(writer['parameter']['header'], ['a', 'b'])
        self.assertEqual(writer['parameter']['path'], '/mnt/admin/pipeline/example')
        self.assertEqual(writer['parameter']['fileName'], 'data.csv')

    def test_non_mysql_jdbc_url_has_no_utf8_suffix(self):
        for db_type, want in (('postgresql', 'jdbc:postgresql://h:5432/db'),
                              ('clickhouse', 'jdbc:clickhouse://h:8123/db')):
            job = json.loads(self.render(db_type, 'h:5432', 'db', 't', ['c'], '', 'u', 'p', '/mnt/x/out.csv'))
            self.assertEqual(job['job']['content'][0]['reader']['parameter']['connection'][0]['jdbcUrl'], want)

    def test_query_sql_mode_replaces_table_and_column(self):
        job = json.loads(self.render('mysql', 'h:3306', 'db', '', [], 'select a,b from t limit 1',
                                     'u', 'p', '/mnt/x/out.csv'))
        param = job['job']['content'][0]['reader']['parameter']
        self.assertEqual(param['querySql'], 'select a,b from t limit 1')
        self.assertNotIn('column', param)
        self.assertNotIn('table', param['connection'][0])
        self.assertEqual(job['job']['content'][0]['writer']['parameter']['header'], [])

    def test_query_sql_and_table_both_missing_raises(self):
        with self.assertRaises(ValueError):
            self.render('mysql', 'h:3306', 'db', '', [], '', 'u', 'p', '/mnt/x/out.csv')

    def test_no_placeholder_residue_in_output(self):
        out = self.render('clickhouse', 'h:8123', 'db', 't', ['c'], '', 'u', 'p', '/mnt/x/o.csv')
        for ph in PLACEHOLDERS:
            self.assertNotIn('"%s"' % ph, out)  # 模板占位符若与渲染脱节会整串残留

    def test_template_placeholders_present(self):
        # 锁模板本身含全部占位符（防 to-csv.json 与渲染函数脱节漂移）
        with open(os.path.join(HERE, '..', 'to-csv.json')) as f:
            template = f.read()
        for ph in PLACEHOLDERS:
            self.assertIn(ph, template)
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd job-template && PYTHONPATH=job/datax ../.venv/bin/python -m unittest discover -s job/datax/tests`
Expected: FAIL（`render_job_config` 不存在）

- [ ] **Step 3: 重构 start.py**

- 顶层仅 import（argparse/os/sys/shutil/datetime/subprocess）+ `render_job_config` 定义；顶层 `config = open('to-csv.json').read()` 移除（import 副作用消除）。
- `render_job_config`：模板路径 `os.path.join(os.path.dirname(os.path.abspath(__file__)), 'to-csv.json')`；`json.loads` 后按 dict 结构改写（reader.name=`'%sreader' % db_type`、username/password、jdbcUrl=`'jdbc:%s://%s/%s' % (db_type, host, database)` 且 mysql 拼 `?useUnicode=true&characterEncoding=utf8`、table+column 或 querySql 二选一、writer.path=dirname/fileName=basename/header=columns）；table 与 query_sql 均空时 raise ValueError；返回 `json.dumps(job, ensure_ascii=False, indent=4)`。
- `__main__` 块：argparse（参数名不变）→ `render_job_config(...)` → 写 `{db_type}_csv.json` → `python datax.py {config_file}` → 产物改名逻辑保持。
- 顺带修复：`args.databasen` 笔误 → `args.database`（45 行）。

- [ ] **Step 4: 跑测试确认通过**

Run: 同 Step 2 命令。
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add job-template/job/datax/start.py job-template/job/datax/tests/test_render.py
git commit -m "feat: datax start.py 渲染函数结构化提取，修复 databasen 笔误/非法 JSON/query_sql 未接线(D5)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 5: D5 — datax-import 种子真实化

**Files:**
- Modify: `myapp/init/init-job-template.json`（datax-import 条目，约 2018-2036 行）
- Test: `myapp/tests/admin/test_init_job_template_seeds.py`

**Interfaces:**
- Produces: 种子 `datax-import` 真实形态（与 Task 4 `render_job_config` 参数一一对应：`--db_type/--host/--database/--table/--query_sql/--columns/--username/--password/--save_path`）。

- [ ] **Step 1: 写失败测试**（`JobTemplateSeedsTest` 类内新增）

```python
    def test_datax_import_seed_realized(self):
        entry = self.seeds['datax-import']
        self.assertTrue(entry.get('force_update'))
        self.assertEqual(entry['image_name'], 'ccr.ccs.tencentyun.com/cube-studio/datax:20240501')
        self.assertEqual(entry['gitpath'], '/job-template/job/datax')
        self.assertEqual(entry['job_template_command'], 'python start.py')
        self.assertNotIn('商业版', entry['job_template_describe'])
        self.assertNotIn('企业版', entry['job_template_describe'])
        self.assertNotIn('enterprise', entry['job_template_expand'])
        group = entry['job_template_args']['数据导入']
        self.assertEqual(set(group), {'--db_type', '--host', '--database', '--table',
                                      '--query_sql', '--columns', '--username', '--password', '--save_path'})
        self.assertEqual(group['--db_type']['choice'], ['mysql', 'postgresql', 'clickhouse'])
        self.assertEqual(group['--db_type']['default'], 'mysql')
        self.assertEqual(group['--save_path']['default'], '/mnt/{{creator}}/pipeline/example/datax-import/data-export.csv')
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv/bin/python myapp/tests/admin/test_init_job_template_seeds.py`
Expected: FAIL（force_update 缺、image 是 python:3.9、args 空）

- [ ] **Step 3: Edit 种子 JSON**

整条目替换（原文 2018-2036 行，从 `"datax-import": {` 到 `"job_template_args": {}\n  },`）：

```json
  "datax-import": {
    "force_update": true,
    "project_name": "数据导入导出",
    "image_name": "ccr.ccs.tencentyun.com/cube-studio/datax:20240501",
    "gitpath": "/job-template/job/datax",
    "image_describe": "datax 数据导入导出",
    "job_template_name": "datax-import",
    "job_template_describe": "datax 数据库导出到 CSV（参数化渲染 job json，mysql/postgresql/clickhouse）",
    "job_template_command": "python start.py",
    "job_template_volume": "",
    "job_template_account": "",
    "job_template_env": "",
    "job_template_expand": {
      "index": 1,
      "rec_job_template": "自定义镜像",
      "help_url": "/job-template/job/datax"
    },
    "job_template_args": {
      "数据导入": {
        "--db_type": {
          "type": "str",
          "item_type": "str",
          "label": "数据库类型",
          "require": 1,
          "choice": [
            "mysql",
            "postgresql",
            "clickhouse"
          ],
          "range": "",
          "default": "mysql",
          "placeholder": "",
          "describe": "源数据库类型（决定 DataX reader 与 jdbcUrl 形态）",
          "editable": 1
        },
        "--host": {
          "type": "str",
          "item_type": "str",
          "label": "地址",
          "require": 1,
          "choice": [],
          "range": "",
          "default": "",
          "placeholder": "host:port，如 mysql-service.infra:3306",
          "describe": "数据库地址（含端口）",
          "editable": 1
        },
        "--database": {
          "type": "str",
          "item_type": "str",
          "label": "数据库",
          "require": 1,
          "choice": [],
          "range": "",
          "default": "",
          "placeholder": "",
          "describe": "库名",
          "editable": 1
        },
        "--table": {
          "type": "str",
          "item_type": "str",
          "label": "表名",
          "require": 0,
          "choice": [],
          "range": "",
          "default": "",
          "placeholder": "",
          "describe": "导出表名（与查询语句二选一）",
          "editable": 1
        },
        "--query_sql": {
          "type": "str",
          "item_type": "str",
          "label": "查询语句",
          "require": 0,
          "choice": [],
          "range": "",
          "default": "",
          "placeholder": "select a,b from t limit 100",
          "describe": "自定义查询（与表名二选一；提供时按 querySql 模式渲染）",
          "editable": 1
        },
        "--columns": {
          "type": "str",
          "item_type": "str",
          "label": "字段名",
          "require": 0,
          "choice": [],
          "range": "",
          "default": "",
          "placeholder": "a,b,c",
          "describe": "导出列（逗号分隔；查询语句模式下留空则导出文件无表头）",
          "editable": 1
        },
        "--username": {
          "type": "str",
          "item_type": "str",
          "label": "用户名",
          "require": 1,
          "choice": [],
          "range": "",
          "default": "",
          "placeholder": "",
          "describe": "数据库用户名",
          "editable": 1
        },
        "--password": {
          "type": "str",
          "item_type": "str",
          "label": "密码",
          "require": 1,
          "choice": [],
          "range": "",
          "default": "",
          "placeholder": "",
          "describe": "数据库密码",
          "editable": 1
        },
        "--save_path": {
          "type": "str",
          "item_type": "str",
          "label": "保存地址",
          "require": 1,
          "choice": [],
          "range": "",
          "default": "/mnt/{{creator}}/pipeline/example/datax-import/data-export.csv",
          "placeholder": "",
          "describe": "导出 CSV 保存路径",
          "editable": 1
        }
      }
    }
  },
```

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv/bin/python myapp/tests/admin/test_init_job_template_seeds.py`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add myapp/init/init-job-template.json myapp/tests/admin/test_init_job_template_seeds.py
git commit -m "feat: datax-import 种子真实化(参数化渲染+datax 镜像+去商业版标记, D5)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 6: D2 — query_exec 新增执行带标识与 kill 函数

**Files:**
- Modify: `myapp/utils/sqllab/query_exec.py`
- Create: `myapp/tests/utils/test_sqllab_kill.py`

**Interfaces:**
- Consumes: `SUPPORTED_ENGINES`（既有）。
- Produces（Task 7/8 消费，签名锁死）:
  - `run_query_with_ident(engine_label, engine_uri, sql, on_ident=None) -> DataFrame`：`with engine.connect() as conn:` 单连接；mysql 先 `SELECT CONNECTION_ID()`、postgres 先 `SELECT pg_backend_pid()`，取到后调 `on_ident({'engine': <label>, 'type': 'mysql_conn_id'|'pg_pid', 'value': <int>})` 再执行查询；其余引擎（含 clickhouse——kill 走文本匹配，执行侧无特殊化）不回调、行为同 `execute_query`；`on_ident=None` 安全。
  - `kill_query(engine_label, engine_uri, task_ctx) -> dict`：`task_ctx = {'ident': dict|None, 'qsql': str, 'username': str, 'start_time': str}`；mysql 执行 `KILL QUERY <conn_id>`、postgres 执行 `SELECT pg_cancel_backend(<pid>)`（ident 从 task_ctx['ident'] 取，mysql/pg 缺 ident raise RuntimeError「该任务无引擎侧查询标识，无法终止」）；clickhouse 执行 `KILL QUERY WHERE user='<username>' AND query LIKE '<qsql>%' AND query_start_time > '<start_time>'`（无需 ident，qsql 单引号双写转义）；成功返回 `{'err_msg': '', 'kill_sql': '<语句>'}`；hive/presto/impala 返回 `{'err_msg': '该引擎暂不支持远程终止'}`（业务降级）；未知引擎 raise RuntimeError。

- [ ] **Step 1: 写失败测试**（新建 `test_sqllab_kill.py`；query_exec 按 importlib 装载，同 `test_sqllab_query_exec.py` 模式）

```python
import importlib.util
import os
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE_PATH = os.path.join(HERE, '..', '..', 'utils', 'sqllab', 'query_exec.py')


def load_module():
    spec = importlib.util.spec_from_file_location('query_exec_kill', MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RunQueryWithIdentTest(unittest.TestCase):
    def setUp(self):
        self.m = load_module()

    def _conn(self, ident_scalar):
        result = mock.Mock()
        result.scalar.return_value = ident_scalar
        conn = mock.Mock()
        conn.execute.return_value = result
        ctx = mock.MagicMock()
        ctx.__enter__.return_value = conn
        return conn, ctx

    def test_mysql_reports_conn_id_before_query(self):
        import pandas as pd
        df = pd.DataFrame({'a': [1]})
        conn, ctx = self._conn(123)
        captured = []
        with mock.patch.object(self.m, 'create_engine') as ce, \
                mock.patch('pandas.read_sql_query', return_value=df):
            ce.return_value.connect.return_value = ctx
            out = self.m.run_query_with_ident('mysql', 'mysql+pymysql://u:p@h/d', 'select 1 limit 1',
                                              on_ident=captured.append)
        self.assertEqual(captured, [{'engine': 'mysql', 'type': 'mysql_conn_id', 'value': 123}])
        self.assertIs(out is not None, True)

    def test_postgres_reports_backend_pid(self):
        conn, ctx = self._conn(456)
        captured = []
        with mock.patch.object(self.m, 'create_engine') as ce, \
                mock.patch('pandas.read_sql_query', return_value=None):
            ce.return_value.connect.return_value = ctx
            self.m.run_query_with_ident('postgres', 'postgresql+psycopg2://u:p@h/d', 'select 1',
                                        on_ident=captured.append)
        self.assertEqual(captured, [{'engine': 'postgres', 'type': 'pg_pid', 'value': 456}])
        self.assertIn('pg_backend_pid()', str(conn.execute.call_args_list[0]))

    def test_clickhouse_no_ident_callback(self):
        captured = []
        with mock.patch.object(self.m, 'create_engine') as ce, \
                mock.patch('pandas.read_sql_query', return_value=None):
            ce.return_value.connect.return_value = mock.MagicMock()
            self.m.run_query_with_ident('clickhouse', 'clickhouse+native://u:p@h/d', 'select 1',
                                        on_ident=captured.append)
        self.assertEqual(captured, [])

    def test_on_ident_none_is_safe(self):
        with mock.patch.object(self.m, 'create_engine') as ce, \
                mock.patch('pandas.read_sql_query', return_value=None):
            ce.return_value.connect.return_value = mock.MagicMock()
            self.m.run_query_with_ident('mysql', 'mysql+pymysql://u:p@h/d', 'select 1')


class KillQueryTest(unittest.TestCase):
    def setUp(self):
        self.m = load_module()

    def _run(self, engine, task_ctx):
        conn = mock.Mock()
        ctx = mock.MagicMock()
        ctx.__enter__.return_value = conn
        with mock.patch.object(self.m, 'create_engine') as ce:
            ce.return_value.connect.return_value = ctx
            res = self.m.kill_query(engine, 'mysql+pymysql://u:p@h/d', task_ctx)
        return res, conn

    def test_mysql_kill_query_by_conn_id(self):
        res, conn = self._run('mysql', {'ident': {'engine': 'mysql', 'type': 'mysql_conn_id', 'value': 123},
                                        'qsql': 's', 'username': 'u', 'start_time': 't'})
        self.assertEqual(res['err_msg'], '')
        self.assertIn('KILL QUERY 123', str(conn.execute.call_args_list[0]))

    def test_postgres_cancel_backend(self):
        res, conn = self._run('postgres', {'ident': {'engine': 'postgres', 'type': 'pg_pid', 'value': 456},
                                            'qsql': 's', 'username': 'u', 'start_time': 't'})
        self.assertEqual(res['err_msg'], '')
        self.assertIn('pg_cancel_backend(456)', str(conn.execute.call_args_list[0]))

    def test_clickhouse_text_match_kill(self):
        res, conn = self._run('clickhouse', {'ident': None, 'qsql': 'select a from t',
                                             'username': 'u1', 'start_time': '2026-12-23 10:00:00'})
        sql = str(conn.execute.call_args_list[0])
        self.assertIn('KILL QUERY WHERE', sql)
        self.assertIn("user='u1'", sql)
        self.assertIn("query LIKE 'select a from t%'", sql)
        self.assertIn("query_start_time > '2026-12-23 10:00:00'", sql)

    def test_mysql_without_ident_raises(self):
        with self.assertRaises(RuntimeError) as ctx:
            self._run('mysql', {'ident': None, 'qsql': 's', 'username': 'u', 'start_time': 't'})
        self.assertIn('查询标识', str(ctx.exception))

    def test_unsupported_engine_returns_degradation_message(self):
        for engine in ('hive', 'presto', 'impala'):
            with mock.patch.object(self.m, 'create_engine'):
                res = self.m.kill_query(engine, 'hive://h:10000/default', {})
            self.assertEqual(res['err_msg'], '该引擎暂不支持远程终止')

    def test_unknown_engine_raises(self):
        with self.assertRaises(RuntimeError):
            self.m.kill_query('oracle', 'oracle://h/d', {})
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv/bin/python myapp/tests/utils/test_sqllab_kill.py`
Expected: FAIL（两函数不存在，AttributeError）

- [ ] **Step 3: 实现**（`query_exec.py` 追加两函数）

- ident 查询用 `conn.execute(sqlalchemy.text('SELECT CONNECTION_ID()')).scalar()`（模块补 `from sqlalchemy import create_engine, text`）；
- kill 语句经新连接 `with create_engine(engine_uri).connect() as conn: conn.execute(text(kill_sql))` 执行；引擎校验先走 `SUPPORTED_ENGINES`。

- [ ] **Step 4: 跑测试确认通过（含既有 query_exec 测试回归）**

Run: `.venv/bin/python myapp/tests/utils/test_sqllab_kill.py && .venv/bin/python myapp/tests/utils/test_sqllab_query_exec.py`
Expected: PASS（后者真实 mysql 用例有 skip 守卫，无 .env.local 时跳过）

- [ ] **Step 5: Commit**

```bash
git add myapp/utils/sqllab/query_exec.py myapp/tests/utils/test_sqllab_kill.py
git commit -m "feat: sqllab query_exec 增执行带引擎标识与三引擎 kill(D2)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 7: D2 — handle_task 接 on_ident 与终态守卫

**Files:**
- Modify: `myapp/utils/sqllab/base_impl.py`（handle_task，42-94 行）
- Test: `myapp/tests/utils/test_sqllab_kill.py`（增 HandleTaskGuardTest 及 helper）

**Interfaces:**
- Consumes: Task 6 `run_query_with_ident`（模块级 import 替换原 `execute_query` import）；`db_commit_helper`/`session_scope`（既有）。
- Produces: handle_task 行为契约——expand 落 `engine_query_ident`；执行前守卫（终态跳过）；except 分支 stopped_by 屏障（Task 8 依赖 expand 的 `stopped_by` 键名）。

- [ ] **Step 1: 写失败测试**（test_sqllab_kill.py 文件头部追加 myapp 侧 import 与 helper，同 `test_pipeline_priority.py` 范式：ensure_mysql_service + app_context + 真实库建行删行）

文件头部追加（`import json`、`import datetime`）：
```python
import json
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, db
from myapp.models.model_sqllab_query import Sqllab_Query
from myapp.utils.sqllab import base_impl


def create_query(status='INIT', expand='{}', engine='mysql', err_msg=''):
    q = Sqllab_Query(
        submit_time=datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        engine_arg1=engine, engine_arg2=os.environ.get('MYSQL_SERVICE', ''),
        qsql='select 1 as a limit 1', username='admin', status=status, expand=expand,
        err_msg=err_msg or None)
    db.session.add(q)
    db.session.commit()
    return q.id


def refresh_query(qid):
    # 独立 session 提交后先 rollback 结束快照事务再读
    db.session.rollback()
    db.session.expire_all()
    return db.session.query(Sqllab_Query).filter_by(id=qid).first()
```

新增测试类：
```python
class HandleTaskGuardTest(unittest.TestCase):
    def tearDown(self):
        db.session.rollback()

    def _cleanup(self, qid):
        db.session.query(Sqllab_Query).filter(Sqllab_Query.id == qid).delete()
        db.session.commit()

    def test_running_persists_ident_and_succeeds(self):
        import pandas as pd
        qid = create_query()

        def fake_run(engine_label, engine_uri, sql, on_ident=None):
            if on_ident:
                on_ident({'engine': 'mysql', 'type': 'mysql_conn_id', 'value': 777})
            return pd.DataFrame({'a': [1]})

        with app.test_request_context():
            with mock.patch.object(base_impl, 'run_query_with_ident', side_effect=fake_run):
                base_impl.handle_task(qid, username='admin')
        q = refresh_query(qid)
        try:
            self.assertEqual(q.status, 'success')
            self.assertEqual(json.loads(q.expand)['engine_query_ident']['value'], 777)
        finally:
            self._cleanup(qid)

    def test_stopped_task_not_executed(self):
        qid = create_query(status='failure', expand='{"stopped_by": "admin"}',
                           err_msg='任务在排队中被用户终止')

        def boom(*a, **k):
            raise AssertionError('已终态任务不应再执行查询')

        with app.test_request_context():
            with mock.patch.object(base_impl, 'run_query_with_ident', side_effect=boom):
                base_impl.handle_task(qid, username='admin')
        q = refresh_query(qid)
        try:
            self.assertEqual(q.status, 'failure')  # 保持 stop 标记的终态与文案
            self.assertEqual(q.err_msg, '任务在排队中被用户终止')
        finally:
            self._cleanup(qid)

    def test_interrupted_query_keeps_stop_message(self):
        qid = create_query(status='running', expand='{"stopped_by": "admin"}')

        def interrupted(*a, **k):
            raise RuntimeError('Query execution was interrupted')

        with app.test_request_context():
            with mock.patch.object(base_impl, 'run_query_with_ident', side_effect=interrupted):
                base_impl.handle_task(qid, username='admin')
        q = refresh_query(qid)
        try:
            self.assertEqual(q.status, 'failure')
            self.assertIn('查询被用户远程终止', q.err_msg)
            self.assertNotIn('Traceback', q.err_msg or '')
        finally:
            self._cleanup(qid)

    def test_failure_without_stop_keeps_traceback(self):
        qid = create_query(status='running', expand='{}')

        def broken(*a, **k):
            raise RuntimeError('connect refused')

        with app.test_request_context():
            with mock.patch.object(base_impl, 'run_query_with_ident', side_effect=broken):
                base_impl.handle_task(qid, username='admin')
        q = refresh_query(qid)
        try:
            self.assertEqual(q.status, 'failure')
            self.assertIn('connect refused', q.err_msg)
        finally:
            self._cleanup(qid)
```

- [ ] **Step 2: 跑测试确认失败**

Run: `bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_sqllab_kill.py'`
Expected: FAIL（handle_task 仍调 execute_query、无守卫/屏障）

- [ ] **Step 3: 实现 handle_task 改造**

- import 行：`from myapp.utils.sqllab.query_exec import run_query_with_ident`（替换 `execute_query`）。
- 执行前（`q.stage = 'execute'` 的 commit 之后）增守卫：`dbsession.rollback()` → 重查 q → `if q.status in ('success', 'failure'): return q.stage, q.status, q.err_msg`。
- 构造 ident 持久化闭包（`_persist_ident`）：expand JSON merge `engine_query_ident`（q 属性直改）+ `db_commit_helper(dbsession)`。
- 执行行改：`result = run_query_with_ident(q.engine_arg1, q.engine_arg2, q.qsql, on_ident=_persist_ident)`。
- except 分支：`if q:` 内先 `dbsession.rollback()` 重查 q 读 expand；带 `stopped_by` → err_msg 置「查询被用户远程终止」、status 置 'failure'；否则照旧（err_msg=traceback、status='failure'）；commit。

- [ ] **Step 4: 跑测试确认通过**

Run: 同 Step 2 命令。
Expected: PASS（4 个新用例 + Task 6 全部用例）

- [ ] **Step 5: Commit**

```bash
git add myapp/utils/sqllab/base_impl.py myapp/tests/utils/test_sqllab_kill.py
git commit -m "feat: sqllab handle_task 接引擎标识上报与终态守卫/竞态屏障(D2)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 8: D2 — Base_Impl.stop 实现

**Files:**
- Modify: `myapp/utils/sqllab/base_impl.py`（Base_Impl.stop，200-202 行；import 行补 kill_query）
- Test: `myapp/tests/utils/test_sqllab_kill.py`（增 StopFlowTest）

**Interfaces:**
- Consumes: Task 6 `kill_query`；Task 7 的 expand `stopped_by` 键名；`g.user`（请求上下文）。
- Produces: `Base_Impl.stop(task_id) -> {'err_msg': str}`——空 err_msg 即成功；业务错误（权限/终态/降级文案）经 err_msg 返回；系统错误（kill_query RuntimeError）原样上抛。

- [ ] **Step 1: 写失败测试**（test_sqllab_kill.py 增）

```python
class StopFlowTest(unittest.TestCase):
    def tearDown(self):
        db.session.rollback()

    def _cleanup(self, qid):
        db.session.query(Sqllab_Query).filter(Sqllab_Query.id == qid).delete()
        db.session.commit()

    def _user(self, name, admin=False):
        return mock.Mock(username=name, **{'is_admin.return_value': admin})

    def _stop(self, qid, user):
        from myapp.utils.sqllab.base_impl import Base_Impl
        with app.test_request_context():
            from flask import g
            g.user = user
            return Base_Impl().stop(qid)

    def test_no_permission_for_stranger(self):
        qid = create_query(status='running')
        res = self._stop(qid, self._user('stranger'))
        try:
            self.assertEqual(res['err_msg'], 'no permission')
        finally:
            self._cleanup(qid)

    def test_terminal_task_rejected(self):
        qid = create_query(status='success')
        res = self._stop(qid, self._user('admin', admin=True))
        try:
            self.assertIn('任务已结束', res['err_msg'])
        finally:
            self._cleanup(qid)

    def test_init_task_cancelled_without_kill(self):
        qid = create_query(status='INIT')
        with mock.patch.object(base_impl, 'kill_query') as kk:
            res = self._stop(qid, self._user('admin', admin=True))
            kk.assert_not_called()
        q = refresh_query(qid)
        try:
            self.assertEqual(res['err_msg'], '')
            self.assertEqual(q.status, 'failure')
            self.assertIn('排队', q.err_msg)
            self.assertEqual(json.loads(q.expand)['stopped_by'], 'admin')
        finally:
            self._cleanup(qid)

    def test_running_mysql_task_killed(self):
        ident = '{"engine_query_ident": {"engine": "mysql", "type": "mysql_conn_id", "value": 999}}'
        qid = create_query(status='running', expand=ident)
        with mock.patch.object(base_impl, 'kill_query',
                               return_value={'err_msg': '', 'kill_sql': 'KILL QUERY 999'}) as kk:
            res = self._stop(qid, self._user('admin', admin=True))
            task_ctx = kk.call_args_list[0][0][2]
        q = refresh_query(qid)
        try:
            self.assertEqual(res['err_msg'], '')
            self.assertEqual(q.status, 'failure')
            self.assertIn('查询被用户远程终止', q.err_msg)
            self.assertEqual(task_ctx['ident']['value'], 999)
            self.assertEqual(task_ctx['qsql'], 'select 1 as a limit 1')
            self.assertTrue(q.end_time)
        finally:
            self._cleanup(qid)

    def test_running_clickhouse_killed_without_ident(self):
        qid = create_query(status='running', engine='clickhouse', expand='{}')
        with mock.patch.object(base_impl, 'kill_query', return_value={'err_msg': ''}) as kk:
            self._stop(qid, self._user('admin', admin=True))
            task_ctx = kk.call_args_list[0][0][2]
        try:
            self.assertIsNone(task_ctx['ident'])
        finally:
            self._cleanup(qid)

    def test_kill_system_error_propagates(self):
        ident = '{"engine_query_ident": {"engine": "mysql", "type": "mysql_conn_id", "value": 999}}'
        qid = create_query(status='running', expand=ident)
        with mock.patch.object(base_impl, 'kill_query', side_effect=RuntimeError('connection lost')):
            with self.assertRaises(RuntimeError):
                self._stop(qid, self._user('admin', admin=True))
        self._cleanup(qid)
```

- [ ] **Step 2: 跑测试确认失败**

Run: `bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_sqllab_kill.py'`
Expected: FAIL（stop 返回「暂未实现」）

- [ ] **Step 3: 实现 stop**

- import 行补 `kill_query`。
- 主体（`with session_scope(nullpool=True) as dbsession:`）：读任务（不存在 raise RuntimeError）；权限（本人或 `g.user.is_admin()`，否则 `{'err_msg': 'no permission'}`）；`status == 'INIT'` → expand 增 `stopped_by`、status='failure'、err_msg='任务在排队中被用户终止'、end_time、commit、`{'err_msg': ''}`；非 running → `{'err_msg': '任务已结束，无需终止'}`；running → `task_ctx = {'ident': json.loads(q.expand or '{}').get('engine_query_ident'), 'qsql': q.qsql, 'username': q.username, 'start_time': q.start_time}` 调 `kill_query`（RuntimeError 上抛）→ 返回 err_msg 非空则透传（降级文案）→ 成功则 expand 增 `stopped_by`、status='failure'、err_msg='查询被用户远程终止'、end_time、commit、`{'err_msg': ''}`。

- [ ] **Step 4: 跑测试确认通过**

Run: 同 Step 2。
Expected: PASS（6 个新用例 + 既有全部）

- [ ] **Step 5: Commit**

```bash
git add myapp/utils/sqllab/base_impl.py myapp/tests/utils/test_sqllab_kill.py
git commit -m "feat: sqllab 远程终止实现(权限/INIT 取消/三引擎 kill/终态文案, D2)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 9: D2 — mysql 真实 kill 集成验收 + 批次回归

**Files:**
- Create: `tests/sqllab_kill_check.py`

**Interfaces:**
- Consumes: Task 6/7/8 全链路；`tests/phase1_sqllab_check.py` 的 check/scenario/refresh_query 结构模式。

- [ ] **Step 1: 写集成脚本**

对齐 phase1_sqllab_check.py（check 汇总 + 非零退出码）+ 两个场景：
1. `scenario_kill_running_query`：建行（qsql=`select sleep(30) as a limit 1`）→ threading 起线程跑 `handle_task(qid, username='admin')` → 主线程轮询（≤10s，`refresh_query`）等 `status == 'running'` 且 expand 含 `engine_query_ident` → `app.test_request_context()` 内 `g.user=mock(username='admin', is_admin=lambda: True)` → `Base_Impl().stop(qid)` → join 线程（超时 35s）→ 断言 `q.status == 'failure'`、`'查询被用户远程终止' in q.err_msg`、总耗时 < 30s（查询真被杀而非自然跑完）。
2. `scenario_cancel_init_task`：建行（不跑 handle_task）→ stop → 断言 failure +「排队」文案 + expand `stopped_by`。
- 场景结束 finally 删行。

- [ ] **Step 2: 跑集成脚本确认通过**

Run: `bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/sqllab_kill_check.py'`
Expected: 两场景 PASS，退出码 0

- [ ] **Step 3: 批次 A 全量回归（防拆东墙）**

Run（依次，全部须 PASS）:
```bash
.venv/bin/python myapp/tests/admin/test_init_job_template_seeds.py
cd job-template && PYTHONPATH=job/data-process ../.venv/bin/python -m unittest discover -s job/data-process/tests && PYTHONPATH=job/datax ../.venv/bin/python -m unittest discover -s job/datax/tests
bash -c 'set -a; source ../.env.local; set +a; cd .. && .venv/bin/python myapp/tests/utils/test_sqllab_kill.py && .venv/bin/python myapp/tests/utils/test_sqllab_query_exec.py'
bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/sqllab_kill_check.py && .venv/bin/python tests/phase1_sqllab_check.py'
bash tests/run_sh_test.sh
```
Expected: 全部 PASS（phase1_sqllab_check / run_sh_test 是既有回归，锁定 D2 改动未破坏 Phase 1 行为）

- [ ] **Step 4: Commit**

```bash
git add tests/sqllab_kill_check.py
git commit -m "feat: sqllab 远程终止 mysql 真实集成验收脚本(D2)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```
