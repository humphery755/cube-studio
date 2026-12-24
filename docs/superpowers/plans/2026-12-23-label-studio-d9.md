# D9 Label Studio 对接实现计划（算子 import/export + LLM 预标注代理）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 实现 D9 三件套——label-studio-import 算子（import/export 双模式）、DOC-17 LLM 预标注代理后端、种子 `label-studio` 条目真实化；真实实例集成验收。

**Architecture:** 算子单目录双模式（launcher 按 --mode 分发，对齐 data-process 范式，requests 调 LS API）；代理后端独立文件 `label_studio_proxy.py`（ML backend 三动词路由 + 调 LLM）注册进 views/__init__.py；种子 force_update 真实化。

**Tech Stack:** Python 3.11 + unittest、requests（通用 python:3.9 镜像已有）、OpenAI 兼容 LLM 协议、Label Studio DRF API（Token 认证）。

**Spec:** `docs/superpowers/specs/2026-12-23-label-studio-d9-design.md`（含无人值守裁决；本计划从其论证）

## Global Constraints

- Token 凭据不写死进任何入库文件（种子 default 空、集成脚本 source .env.local 的 `LABEL_STUDIO_HOST`/`LABEL_STUDIO_TOKEN`）。
- 错误语义：401=Token 无效、404=项目不存在、连接失败/5xx=不可达——全部显式消息 + 非零退出/5xx，禁止静默或假成功（D9 反目标）。
- 不碰 WIP 文件（改动面：`job-template/job/label-studio-import/` 新目录、`myapp/init/init-job-template.json`、`myapp/views/label_studio_proxy.py` 新文件、`myapp/views/__init__.py`（确认无 WIP 后加一行 import）、`myapp/tests/`、根级 `tests/`）。
- 种子 add-only + 条目 force_update；enum default=choice[0]；bool choice=[]（批次 A 已踩实的 schema 契约）。
- 单文件 ≤1000 行；commit 中文 Conventional Commits + `Co-Authored-By: Claude Code <noreply@anthropic.com>`；逐任务只 add 产出文件。
- 测试命令：
  - 算子：`cd job-template && PYTHONPATH=job/label-studio-import ../.venv/bin/python -m unittest discover -s job/label-studio-import/tests`
  - 代理单测：`bash -c 'set -a; source .env.local; set +a; .venv/bin/python -m unittest discover -s myapp/tests/views -p test_label_studio_proxy.py'`
  - 契约：`.venv/bin/python myapp/tests/admin/test_init_job_template_seeds.py`
  - 集成：`bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/label_studio_check.py'`

## Review Focus

1. **LS 不可达/401/404 假成功**（算子错误语义）→ Task 1/2：mock 对应状态码断言 SystemExit 非零与消息区分。
2. **export 静默丢未标注任务** → Task 2：`--only_annotated` 显式参数（false 时 URL 带 `download_all_tasks=true`）。
3. **LLM 不可达/输出非法的假应答** → Task 4：LLM 异常→5xx（mock 断言）、非法输出→result 空数组。
4. **代理路由漏注册**（views/__init__.py 漏 import 路由整组消失）→ Task 4：注册断言。
5. **import 响应未带 task_ids** → Task 1：POST 需 `?return_task_ids=true`，断言缺 task_ids 非零退出。

---

### Task 1: 算子 import 模式

**Files:**
- Create: `job-template/job/label-studio-import/launcher.py`、`job-template/job/label-studio-import/tests/test_launcher.py`（含 tests/ 目录）
- Create: `job-template/job/label-studio-import/Dockerfile`、`build.sh`（对齐 data-process 目录最小形态——镜像 python:3.9 基底）

**Interfaces:**
- Produces: `launcher.py` 顶层函数——`build_tasks_from_file(path, fmt)`（fmt∈auto/JSON/CSV；返回任务 list，构造失败 raise ValueError）、`run_import(args)`（发 POST、校验、落日志；失败 `sys.exit(非零)`）。Task 2 将在此文件追加 `run_export(args)` 与 `--mode` 分发。

- [ ] **Step 1: 写失败测试**（test_launcher.py；importlib 按路径装载 launcher 同 test_render.py 模式；mock `requests.post`）

用例（python 代码给断言骨架）：
```python
class BuildTasksTest(unittest.TestCase):
    def test_jsonl_bare_object_wrapped_in_data(self):
        # 每行 {"text": "a"} → [{"data": {"text": "a"}}]；{"data": {...}} 原样
    def test_csv_header_to_task_data(self):
        # "text,label\nhello,x\n" → [{"data": {"text": "hello", "label": "x"}}]
    def test_image_list_each_line_image_field(self):
        # 每行路径（http…或 /mnt…）→ [{"data": {"image": <path>}}]
    def test_auto_by_extension(self):
        # .jsonl/.csv/.txt 三后缀的 format 判定；无法判定（如 .bin）raise ValueError

class RunImportTest(unittest.TestCase):
    def test_post_with_token_and_return_task_ids(self):
        # mock requests.post：断言 url == host+/api/projects/1/import?return_task_ids=true、
        # headers Authorization: Token <t>、json=tasks；resp 200 {"task_ids": [1,2]} → 正常返回
    def test_missing_task_ids_exits_nonzero(self):
        # resp 200 但响应无 task_ids → SystemExit 非零、stderr 含 task_ids
    def test_401_token_invalid_message(self):
        # resp.status_code=401 → SystemExit，消息含 Token
    def test_404_project_not_found_message(self):
        # resp.status_code=404 → SystemExit，消息含 项目
    def test_connection_error_exits_nonzero(self):
        # requests.post raise ConnectionError → SystemExit，消息含 不可达
```

- [ ] **Step 2: 跑失败**：`cd job-template && PYTHONPATH=job/label-studio-import ../.venv/bin/python -m unittest discover -s job/label-studio-import/tests` → FAIL（launcher 不存在）

- [ ] **Step 3: 实现 launcher.py**

- argparse：`--mode`（choices import/export，必填）、`--label_studio_host`、`--token`、`--project_id`（int）、`--dataset_path`、`--format`（choices auto/JSON/CSV，default auto）；`__main__` 按 mode 分发（Task 2 前先只接 import）。
- `build_tasks_from_file`：auto 按扩展名（.jsonl/.json→JSON、.csv→CSV、.txt→图片清单——每行 strip 非空；判定不了 raise ValueError 提示显式指定 --format）；JSON 形态逐行 json.loads（行坏 raise ValueError 带行号）；CSV 用 csv.DictReader；图片清单每行一路径（校验行非空）。
- `run_import`：`requests.post('%s/api/projects/%s/import?return_task_ids=true' % (host.rstrip('/'), project_id), headers={'Authorization': 'Token %s' % token}, json=tasks, timeout=60)`；2xx 且响应 dict 含非空 `task_ids` → 打印成功日志返回；否则 `sys.exit(1)` 并 stderr 打印明确错误（401→「Token 无效或无权限」、404→「项目不存在」、其余→状态码+响应体截断；ConnectionError/Timeout 捕获转「Label Studio 不可达」——**捕获后转义退出不是吞异常：语义完整保留在退出码与消息**）。

- [ ] **Step 4: 跑过**（本任务全绿）

- [ ] **Step 5: Commit**
```bash
git add job-template/job/label-studio-import/
git commit -m "feat: label-studio import 算子(三形态任务构造+显式错误语义, D9)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 2: 算子 export 模式

**Files:**
- Modify: `job-template/job/label-studio-import/launcher.py`
- Test: `job-template/job/label-studio-import/tests/test_launcher.py`（增 RunExportTest）

**Interfaces:**
- Consumes: Task 1 的 argparse/mode 分发骨架。
- Produces: `run_export(args)`——GET formats 校验、GET export（`download_all_tasks` 按 `--only_annotated`）、落盘校验。

- [ ] **Step 1: 写失败测试**（mock `requests.get`）

```python
class RunExportTest(unittest.TestCase):
    def test_export_formats_validated_then_downloaded(self):
        # get 第一次返回 {"formats":[{"name":"JSON"},...]}，第二次返回导出字节
        # 断言第二个 GET 的 url 带 exportType=JSON；resp.content 写入 save_path；文件非空
    def test_only_annotated_false_adds_download_all_tasks(self):
        # only_annotated=False → 第二个 GET url 含 download_all_tasks=true；True → 不含
    def test_format_not_in_available_list_exits_nonzero(self):
        # 所选 YOLO 不在 formats 列 → SystemExit，消息含可用清单
    def test_empty_export_file_exits_nonzero(self):
        # content 为空 → SystemExit 消息含 空
```

- [ ] **Step 2: 跑失败**（run_export 不存在）
- [ ] **Step 3: 实现**：argparse 增 `--export_format`（default JSON）、`--only_annotated`（str2bool，default True）、`--save_path`；`run_export`：GET `%s/api/projects/%s/export/formats`（2xx 校验）→ 所选格式不在 `[f['name'] for f in resp['formats']]` → 非零退出（消息列可用值）→ GET `.../export?exportType=<fmt>`（only_annotated 为 False 时附 `&download_all_tasks=true`）→ 写 `args.save_path`（父目录 makedirs）→ 文件空则非零退出。错误语义同 Task 1（401/404/不可达）。
- [ ] **Step 4: 跑过**（全部用例）
- [ ] **Step 5: Commit**
```bash
git add job-template/job/label-studio-import/launcher.py job-template/job/label-studio-import/tests/test_launcher.py
git commit -m "feat: label-studio export 算子(formats 校验+only_annotated 显式化, D9)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 3: 种子 label-studio 真实化

**Files:**
- Modify: `myapp/init/init-job-template.json`（label-studio 条目）
- Test: `myapp/tests/admin/test_init_job_template_seeds.py`

**Interfaces:**
- Produces: 种子参数与 Task 1/2 的 argparse 一一同名（--mode/--label_studio_host/--token/--project_id/--dataset_path/--format/--export_format/--only_annotated/--save_path）。

- [ ] **Step 1: 写失败测试**
```python
    def test_label_studio_seed_realized(self):
        entry = self.seeds['label-studio']
        self.assertTrue(entry.get('force_update'))
        self.assertEqual(entry['gitpath'], '/job-template/job/label-studio-import')
        self.assertEqual(entry['job_template_command'], 'python3 launcher.py')
        self.assertNotIn('商业版', entry['job_template_describe'])
        self.assertNotIn('enterprise', entry['job_template_expand'])
        self.assertTrue(entry['job_template_volume'].startswith('/data/k8s/kubeflow'))
        group = entry['job_template_args']['标注对接']
        self.assertEqual(set(group), {'--mode', '--label_studio_host', '--token', '--project_id',
                                      '--dataset_path', '--format', '--export_format',
                                      '--only_annotated', '--save_path'})
        self.assertEqual(group['--mode']['choice'], ['import', 'export'])
        self.assertEqual(group['--token']['default'], '')  # 凭据不入种子
```

- [ ] **Step 2: 跑失败**（现状：无 force_update、args 空、describe 带(商业版)）
- [ ] **Step 3: Edit 种子**：整条目替换——force_update true、image 保持 python:3.9、describe「标注数据集导入导出（Label Studio 对接）」、expand 去 enterprise、volume `/data/k8s/kubeflow/pipeline/workspace/(hostpath):/mnt/`、args「标注对接」组九参数（--mode enum import/export default import；--label_studio_host str default `http://127.0.0.1:8090`（dev 实例地址作默认值合理——非凭据）；--token str default 空；--project_id int default 1；--dataset_path str default `/mnt/{{creator}}/label-studio/tasks.csv`；--format enum auto/JSON/CSV；--export_format enum JSON/JSON_MIN/CSV/TSV/COCO/YOLO default JSON；--only_annotated bool default true；--save_path str default `/mnt/{{creator}}/label-studio/export/p{{project_id}}.json`）。
- [ ] **Step 4: 跑过**（契约全绿）
- [ ] **Step 5: Commit**
```bash
git add myapp/init/init-job-template.json myapp/tests/admin/test_init_job_template_seeds.py
git commit -m "feat: label-studio 种子真实化(九参数+去商业版, D9)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 4: DOC-17 LLM 预标注代理后端

**Files:**
- Create: `myapp/views/label_studio_proxy.py`
- Modify: `myapp/views/__init__.py`（增 import；先确认该文件无 WIP 改动——git status 核对）
- Test: `myapp/tests/views/test_label_studio_proxy.py`（新）

**Interfaces:**
- Produces: 路由 `GET/POST /proxy/labelstudio/<field>/<model_type>/health|setup|predict`（**实现时看 views/route.py 的裸路由先例择一注册形态**）；`parse_label_config(xml_str) -> (from_name, to_name, [choices])` 纯函数（ElementTree 解析 Choices 控件）。

- [ ] **Step 1: 写失败测试**（app_context + app.test_client；mock requests.post 到 LLM；conf 的 LLM_* 用 mock.patch.dict 设假值）

```python
class LabelStudioProxyTest(unittest.TestCase):
    def test_parse_label_config_choices(self):
        # 样例 XML（Text name="text" + Choices name="sentiment" toName="text" + 两个 Choice）
        # → ('sentiment', 'text', ['正面', '负面'])
    def test_health_and_setup_stubs(self):
        # GET health → 200 {"status": "UP"}；POST setup → 200（LS 注册流程要求）
    def test_predict_maps_llm_choice(self):
        # mock LLM 返回内容"正面" → 响应 list[0]['result'][0]['value']['choices'] == ['正面']
        # 且 from_name/to_name/type 正确
    def test_predict_invalid_llm_output_empty_result(self):
        # mock LLM 返回不合法输出 → 该任务 result == []，不 5xx
    def test_predict_llm_unreachable_5xx(self):
        # mock requests.post raise ConnectionError → 响应 5xx，消息含 LLM 不可达
    def test_predict_missing_llm_config_500(self):
        # conf 不含 LLM_BASE_URL → 500 明确消息
    def test_route_registered(self):
        # import myapp.views 后 test_client.get('/proxy/labelstudio/text/llm/health') 非 404
```

- [ ] **Step 2: 跑失败**（模块不存在/路由 404）
- [ ] **Step 3: 实现 `label_studio_proxy.py`**：
- `parse_label_config`：ElementTree find `.//Choices`（取 name=from_name、toName=to_name）+ `.//Choice` value 列表；缺 Choices 控件 raise ValueError（预测域为空）。
- `health`：返回 `{"status": "UP"}`（LS 探活 1 秒超时——不查 LLM 可达性，探活语义是 backend 存活）。
- `setup`：返回 200 空对象（注册握手桩）。
- `predict`：读 conf（`LLM_BASE_URL`/`LLM_API_KEY`/`LLM_MODEL`）——缺失 500 明确消息；逐任务 `task['data'][field]` 取文本（字段缺失→该任务 result 空数组）→ requests.post（OpenAI 兼容，messages=[system: 按 | 分隔候选单选、user: 文本]，timeout 60）→ 解析 `choices[0].message.content` 匹配合法标签（精确匹配，匹配不到→空 result）→ 汇总返回预测数组；**ConnectionError/Timeout → 5xx**（铁律：系统错误不假应答；预测服务对 LS 是原子的，不做部分降级）。
- `views/__init__.py` 增 `from . import label_studio_proxy  # noqa`（对齐既有 import 列表位置）。
- [ ] **Step 4: 跑过** + 契约测试回归绿。
- [ ] **Step 5: Commit**
```bash
git add myapp/views/label_studio_proxy.py myapp/views/__init__.py myapp/tests/views/test_label_studio_proxy.py
git commit -m "feat: LLM 预标注代理后端(ML backend 三路由+显式错误语义, DOC-17/D9)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 5: 真实实例集成验收 + 全量回归

**Files:**
- Create: `tests/label_studio_check.py`

**Interfaces:**
- Consumes: Task 1-4 全链路（真实 LS 实例 + .env.local Token + 真实 LLM）。

- [ ] **Step 1: 写集成脚本**（对齐 phase1_sqllab_check 的 check/scenario 结构 + 非零退出码）：

场景：
1. `scenario_import_export_roundtrip`：POST /api/projects/（title=`cube-d9-check-<ts>`、label_config=文本分类 XML）→ launcher import（CSV 2 任务：`text,sentiment` 表头）→ GET tasks 校验 2 条 → POST /api/tasks/<id>/annotations（每任务 1 条 choices 标注）→ launcher export（JSON、only_annotated=True）→ 落盘校验含标注内容 → finally DELETE /api/projects/<id>。
2. `scenario_proxy_predict_direct`：POST /proxy/labelstudio/text/llm-proxy/predict（body={tasks:[{data:{text:'好产品'}}], label_config:同上 XML}）→ 响应 result 形态校验（真实 LLM 调用——LLM 返回内容不可控，断言形态不断言具体标签值）。
3. `scenario_proxy_end_to_end`（分级）：POST /api/projects/<id>/ml（url=`http://127.0.0.1:8080/proxy/labelstudio/text/llm-proxy`）→ 被拒（ML_BLOCK_LOCAL_IP）则换宿主局域网 IP 重试 → 仍拒则场景记 SKIP（非 FAIL，输出环境受限说明）→ 通则触发 LS 侧预测（触发端点实现时按 LS 源码 ml/api.py 核实）→ 校验预测入库 → finally 删项目。

- [ ] **Step 2: 跑集成**（真实实例；预期 1/2 PASS、3 视环境 PASS 或 SKIP）
- [ ] **Step 3: 全量回归**：
```bash
.venv/bin/python myapp/tests/admin/test_init_job_template_seeds.py
cd job-template && PYTHONPATH=job/label-studio-import ../.venv/bin/python -m unittest discover -s job/label-studio-import/tests && PYTHONPATH=job/datax ../.venv/bin/python -m unittest discover -s job/datax/tests && PYTHONPATH=job/data-process ../.venv/bin/python -m unittest discover -s job/data-process/tests
bash -c 'set -a; source .env.local; set +a; .venv/bin/python -m unittest discover -s myapp/tests/views -p test_label_studio_proxy.py && .venv/bin/python -m unittest discover -s myapp/tests/utils -p test_sqllab_kill.py'
bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/label_studio_check.py && .venv/bin/python tests/sqllab_kill_check.py && .venv/bin/python tests/phase1_sqllab_check.py'
```
全绿（批次 A 三个集成脚本回归防拆东墙）。

- [ ] **Step 4: Commit**
```bash
git add tests/label_studio_check.py
git commit -m "feat: label-studio 真实实例集成验收脚本(往返+预标注端到端, D9)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```
