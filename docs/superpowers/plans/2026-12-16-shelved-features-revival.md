# 雪藏功能复活 · 第一批 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 按已批准设计补齐六个雪藏功能的闭环：GPU 上限生效、beat 定时恢复、三处菜单、Pipeline.priority 下发、service_pipeline 编排编辑闭环。

**Architecture:** 全部为既有代码接线/改造（无新框架）：config.py 双写（主+overlay）、home.py 菜单三处、view_pipeline/view_task 等视图逐行接线、view_service_pipeline 既有端点契约改造（visionPlus scenes 复用）、一个 NULL 回填 alembic 迁移。测试两层：`myapp/test_*.py` 单测（需 source .env.local）+ `tests/shelved_revival_check.py` dev 栈集成（对齐 `tests/phase1_*_check.py` 模式）。

**Tech Stack:** Flask-AppBuilder 4.3.7 / SQLAlchemy 1.4.x / alembic / celery beat / React17+TS（vision、visionPlus，不重建 bundle）/ unittest。

**Spec:** `docs/superpowers/specs/2026-12-16-shelved-features-revival-design.md`（本计划从其论证；执行者需同时读设计文档）

## Global Constraints

- **不 commit/push**：项目约定覆盖技能默认——所有改动停留工作树由用户验收，任务以「验证通过」收尾，无 commit 步骤。
- **config.py 双写**：改 `myapp/config.py` 必须同步 `install/kubernetes/cube/overlays/config/config.py`（k8s configmap 覆盖镜像内文件），每个任务交付说明列出双写文件。
- **bundle 不重建**：vision/visionPlus 源码改动不构建产物入库（工作树有跨会话 WIP）；前端验证走 dev server（:3001/:3002）。
- **测试环境**：单测命令统一 `bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/test_xxx.py'`（导入 myapp 需 .env.local 环境变量）；集成检查需 dev 后端运行（`./run.sh dev start`）。
- 假成功/静默降级零容忍：失败即失败如实输出；SQLAlchemy 必须 1.4.x；单文件 ≤1000 行。
- 工作树既有 WIP（前会话 phase1 文件）不触碰。

## Review Focus

1. **priority NULL 存量行打断 run**：`make_workflow_yaml` 的 `PRIORITY_MAP[None]` KeyError——任何未回填库的存量 pipeline 一运行就崩 → Task 5 迁移测试钉住（NULL→'high'、非空不动）。
2. **编辑闭环产出与 run 契约错配**：visionPlus 把分组 key 原样写入节点，run 消费字面 `'endpoint'`/`'mq'`——错一个字符编辑闭环即静默失效 → Task 6 断言 key 精确相等。
3. **config POST 越权与坏请求体**：任何登录用户改任意服务流 / 非 dict 请求体落库 → Task 7 集成断言（非 creator 非 admin 拒绝、坏 body 拒绝）。
4. **GPU 收敛边界**：`gpu_num >= src >= MAX` 与 `gpu_num >= MAX >= src` 两分支及卡型保留 → Task 1 单测矩阵逐分支覆盖。
5. **priority 值域外值直写**（REST PUT 走 marshmallow 不经表单）→ Task 4 单测 KeyError + Task 8 集成 PUT 拒绝。

---

### Task 1: MAX_TASK_GPU 补定义 + 接入活链路

**Files:**
- Modify: `myapp/config.py`（资源限制区，`MAX_TASK_CPU/MAX_TASK_MEM` 附近）
- Modify: `install/kubernetes/cube/overlays/config/config.py`（同步）
- Modify: `myapp/views/view_task.py:276`（pre_add）、`:349`（pre_update）
- Modify: `myapp/views/view_notebook.py:203`
- Modify: `myapp/views/view_nni.py:721`
- Test: `myapp/test_max_task_gpu.py`

**Interfaces:**
- Consumes: 既有 `myapp.utils.core.check_resource_gpu(resource_gpu, src_resource_gpu=None) -> str`（不改其实现）。
- Produces: `conf['MAX_TASK_GPU'] == 8`；四个视图的 memory/cpu 检查处各补一行 GPU 检查（形态与既有行完全一致）。

- [ ] **Step 1: 写失败测试 `myapp/test_max_task_gpu.py`**

```python
import unittest
from types import SimpleNamespace
from flask import g
from myapp import app, conf
from myapp.utils.core import check_resource_gpu


class TestMaxTaskGpu(unittest.TestCase):
    def test_conf_key(self):
        self.assertEqual(conf['MAX_TASK_GPU'], 8)

    def test_clamp_non_admin(self):
        with app.test_request_context():
            g.user = SimpleNamespace(is_admin=lambda: False)
            conf['MAX_TASK_GPU'] = 2
            try:
                self.assertEqual(check_resource_gpu('20'), '2')        # gpu>=MAX>=src
                self.assertEqual(check_resource_gpu('20', '1'), '2')   # gpu>=MAX>=src(1)
                self.assertEqual(check_resource_gpu('1', '3'), '3')    # gpu>=src>=MAX → src
                self.assertEqual(check_resource_gpu('1'), '1')         # 未超限透传
                self.assertEqual(check_resource_gpu('0'), '0')
                self.assertEqual(check_resource_gpu('20(V100)'), '2(V100)')  # 收敛保留卡型
            finally:
                conf['MAX_TASK_GPU'] = 8

    def test_admin_passthrough(self):
        with app.test_request_context():
            g.user = SimpleNamespace(is_admin=lambda: True)
            self.assertEqual(check_resource_gpu('20'), '20')


if __name__ == '__main__':
    unittest.main()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/test_max_task_gpu.py'`
Expected: FAIL —— `KeyError: 'MAX_TASK_GPU'`

- [ ] **Step 3: 实现——config 补键（两份）+ 四处接线**

- `myapp/config.py` 与 overlay config.py 各补一行：`MAX_TASK_GPU = 8`（注释：平台单任务 GPU 上限，非 admin 超限自动收敛）。
- 四处接线（对齐各自 memory/cpu 行的形态）：
  - `view_task.py` pre_add（:276 附近）：`item.resource_gpu = core.check_resource_gpu(item.resource_gpu)`
  - `view_task.py` pre_update（:349 附近）：`item.resource_gpu = core.check_resource_gpu(item.resource_gpu, self.src_item_json.get('resource_gpu', None))`
  - `view_notebook.py:203` 后：同 pre_update 形态（src_item_json 取 resource_gpu）
  - `view_nni.py:721` 后：同形态（注意该处已有的 `if self.src_item_json else None` 条件，GPU 行复制该条件）

- [ ] **Step 4: 跑测试确认通过**

Run: 同 Step 2。Expected: OK（3 tests）
另跑：`bash -c 'set -a; source .env.local; set +a; .venv/bin/python -m py_compile myapp/views/view_task.py myapp/views/view_notebook.py myapp/views/view_nni.py'`（编译无错）。

- [ ] **Step 5: 双写自查**

Run: `git diff --stat myapp/config.py install/kubernetes/cube/overlays/config/config.py`——两个文件都在 diff 中。集成级收敛验证（任务创建）在 Task 8。

---

### Task 2: beat 三任务解注释恢复调度

**Files:**
- Modify: `myapp/config.py:506-532`（三块注释解注释）
- Modify: `install/kubernetes/cube/overlays/config/config.py:506-532`（同步）
- Test: `myapp/test_beat_schedule.py`

**Interfaces:**
- Produces: `conf['beat_schedule']` 含三键；celery 任务注册表含 `task.delete_notebook` 等（任务体已存在，不动）。

- [ ] **Step 1: 写失败测试 `myapp/test_beat_schedule.py`**

```python
import unittest
from myapp import conf
from myapp.tasks.celery_app import celery_app
import myapp.tasks.schedules  # noqa: F401 触发任务注册


class TestBeatSchedule(unittest.TestCase):
    def test_three_tasks_scheduled(self):
        self.assertLessEqual(
            {'task.delete_notebook', 'task.push_workspace_size', 'task.adjust_node_resource'},
            set(conf['beat_schedule'].keys()))

    def test_tasks_registered(self):
        for name in ('task.delete_notebook', 'task.push_workspace_size', 'task.adjust_node_resource'):
            self.assertIn(name, celery_app.tasks)


if __name__ == '__main__':
    unittest.main()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/test_beat_schedule.py'`
Expected: FAIL —— beat_schedule 键缺失（三个键当前被注释）

- [ ] **Step 3: 实现——两份 config 解注释三块**

只删 `# ` 前缀，调度周期维持原值（`task_delete_notebook` 为 `crontab(minute='1', hour='4')`，其余两块原注释内的 schedule 原样恢复）。行为语义（清理范围 GPU-only 等）维持上游，不扩围。

- [ ] **Step 4: 跑测试确认通过**

Run: 同 Step 2。Expected: OK（2 tests）

- [ ] **Step 5: 双写自查**（同 Task 1 Step 5 形态）

---

### Task 3: 菜单两处——标注平台指向 + AIHub 全部应用

**Files:**
- Modify: `myapp/views/home.py:189-196`（label_platform）
- Modify: `myapp/views/home.py:454-486`（model_market.children 首位插 model_all）
- Modify: `myapp/views/view_aihub.py:159-166`（Aihub_Api 补 add_more_info）
- Test: `myapp/test_home_menu.py`

**Interfaces:**
- Produces: `label_platform` = `{menu_type:'iframe', url:'/labelstudio/', disable:True}`；`model_all` = model_market.children[0]，`{menu_type:'api', url:'/model_market/all/api/'}` 无 disable。

- [ ] **Step 1: 写失败测试 `myapp/test_home_menu.py`**

```python
import unittest
from myapp import app, appbuilder
from myapp.views.home import Myapp


def _menu():
    view = next(v for v in appbuilder.views if isinstance(v, Myapp))
    with app.test_request_context('/myapp/menu'):
        ret = view.menu()
        return ret.get_json() if hasattr(ret, 'get_json') else ret


class TestHomeMenu(unittest.TestCase):
    def test_label_platform(self):
        groups = {g['name']: g for g in _menu()}
        item = next(c for c in groups['data']['children'] if c['name'] == 'label_platform')
        self.assertEqual(item['menu_type'], 'iframe')
        self.assertEqual(item['url'], '/labelstudio/')
        self.assertTrue(item.get('disable'))

    def test_model_all(self):
        groups = {g['name']: g for g in _menu()}
        market = groups['ai_hub']['children'][0]
        self.assertEqual(market['name'], 'model_market')
        first = market['children'][0]
        self.assertEqual(first['name'], 'model_all')
        self.assertEqual(first['menu_type'], 'api')
        self.assertEqual(first['url'], '/model_market/all/api/')
        self.assertNotIn('disable', first)


if __name__ == '__main__':
    unittest.main()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/test_home_menu.py'`
Expected: FAIL —— menu_type/url 为旧值、model_all 不存在

- [ ] **Step 3: 实现**

- home.py label_platform 条目：`"menu_type": "api"` → `"iframe"`；`"url": "/metadata_table_modelview/api/"` → `"/labelstudio/"`；`"disable": True` 维持。
- home.py model_market 的 children 列表首位插入 model_all 条目（title「全部应用」，icon 复用 model_visual 条目的 icon 串，menu_type api，url `/model_market/all/api/`）。
- view_aihub.py `Aihub_Api` 类体补 override（对齐 :92-98 的 Aihub_visual_Api 模式）：

```python
    def add_more_info(self, response, **kwargs):
        response['list_ui_type'] = 'card'
        response['list_ui_args'] = {"card_width": '23%', "card_heigh": '250px'}
```

- [ ] **Step 4: 跑测试确认通过**

Run: 同 Step 2。Expected: OK（2 tests）
另：`bash -c 'set -a; source .env.local; set +a; .venv/bin/python -m py_compile myapp/views/home.py myapp/views/view_aihub.py'`。卡片渲染走查在 Task 8。

---

### Task 4: Pipeline.priority 三点接线

**Files:**
- Modify: `myapp/views/view_pipeline.py:79-122`（make_workflow_yaml：模块级 PRIORITY_MAP + spec.priority）
- Modify: `myapp/views/view_pipeline.py:583`（Base edit_columns）、`:1309`（Api edit_columns）
- Modify: `myapp/views/view_pipeline.py`（Base `edit_form_extra_fields` 补 priority SelectField；`pre_update`:870 补值域校验）
- Modify: `myapp/vision/src/components/FlowEditor/components/EditorBody/components/Setting/index.tsx:244`（Dropdown 去 disabled）
- Test: `myapp/test_pipeline_priority.py`

**Interfaces:**
- Produces: `PRIORITY_MAP = {'high': 100, 'low': 10}`（view_pipeline 模块级）；`make_workflow_yaml(pipeline, workflow_label, hubsecret_list, dag_templates, containers_templates, dbsession=db.session)` 返回的 CRD `spec.priority` 为映射 int、值域外 KeyError；两处 edit_columns 含 `'priority'`。

- [ ] **Step 1: 写失败测试 `myapp/test_pipeline_priority.py`**

```python
import unittest
from types import SimpleNamespace
from myapp import app
from myapp.views.view_pipeline import make_workflow_yaml, PRIORITY_MAP, \
    Pipeline_ModelView_Base, Pipeline_ModelView_Api


def _pipeline(priority):
    return SimpleNamespace(name='p-test', describe='d',
                           project=SimpleNamespace(pipeline_namespace='ns'),
                           parallelism=1, priority=priority)


class TestPipelinePriority(unittest.TestCase):
    def test_priority_map(self):
        self.assertEqual(PRIORITY_MAP, {'high': 100, 'low': 10})

    def test_crd_high_low(self):
        with app.app_context():
            for p, want in (('high', 100), ('low', 10)):
                crd = make_workflow_yaml(_pipeline(p), {}, [], [], [])
                self.assertEqual(crd['spec']['priority'], want)

    def test_crd_invalid_fails_fast(self):
        with app.app_context():
            with self.assertRaises(KeyError):
                make_workflow_yaml(_pipeline('mid'), {}, [], [], [])

    def test_edit_columns(self):
        self.assertIn('priority', Pipeline_ModelView_Base.edit_columns)
        self.assertIn('priority', Pipeline_ModelView_Api.edit_columns)


if __name__ == '__main__':
    unittest.main()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/test_pipeline_priority.py'`
Expected: FAIL —— ImportError（PRIORITY_MAP 未定义）

- [ ] **Step 3: 实现**

- view_pipeline.py 模块级（make_workflow_yaml 上方）加 `PRIORITY_MAP = {'high': 100, 'low': 10}`；`workflow_crd_json['spec']` 内补 `"priority": PRIORITY_MAP[pipeline.priority]`（与 parallelism 同层，值域外 KeyError 即上抛）。
- Base `edit_columns`（:583）与 Api `edit_columns`（:1309）各追加 `'priority'`。
- Base `edit_form_extra_fields` 补：

```python
        "priority": SelectField(
            _('调度优先级'),
            description=_("任务流优先级，high 优先调度，low 兜底"),
            widget=Select2Widget(),
            choices=[['high', 'high'], ['low', 'low']],
            default='high'
        ),
```

- Base `pre_update`（:870）开头补值域校验（PUT 走 marshmallow 不经 SelectField）：

```python
        if getattr(item, 'priority', None) is not None and item.priority not in PRIORITY_MAP:
            raise MyappException('priority 必须为 high 或 low，当前值: %s' % item.priority)
```

（`MyappException` 已在 view_pipeline import 域内；若无需补 import。）

- vision `Setting/index.tsx:244` 删除 Dropdown 的 `disabled` 属性行（其余不动）。

- [ ] **Step 4: 跑测试确认通过**

Run: 同 Step 2。Expected: OK（4 tests）
另：`bash -c 'set -a; source .env.local; set +a; .venv/bin/python -m py_compile myapp/views/view_pipeline.py'`。PUT 集成拒绝与 vision 下拉走查在 Task 8。

---

### Task 5: priority NULL 回填迁移

**Files:**
- Create: `myapp/migrations/versions/c3d4e5f6a7b8_.py`（revision 'c3d4e5f6a7b8'，down_revision 'a1c2d3e4f5a6'——当前 head 已核实）
- Test: `myapp/test_migration_backfill_priority.py`

**Interfaces:**
- Produces: 迁移 `upgrade()` 执行 `UPDATE pipeline SET priority='high' WHERE priority IS NULL`；`downgrade()` 对称 `... SET priority=NULL WHERE priority='high'`（回填不可精确逆推，注释记档）。

- [ ] **Step 1: 写失败测试 `myapp/test_migration_backfill_priority.py`**

按 `myapp/test_migration_b7c4e1a9d2f3.py` 的既有范式（sqlite 内存库 + alembic 按版本推进）：先升级到 `a1c2d3e4f5a6`，向 pipeline 表插入一行 priority=NULL 的记录，再升级到 `c3d4e5f6a7b8`，断言该行 priority=='high'；再插一行 priority='low'，断言迁移后仍为 'low'（非空不动）。

- [ ] **Step 2: 跑测试确认失败**

Run: `bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/test_migration_backfill_priority.py'`
Expected: FAIL —— 目标 revision 不存在（KeyError/RevisionError）

- [ ] **Step 3: 实现迁移文件**

```python
def upgrade():
    op.execute("UPDATE pipeline SET priority='high' WHERE priority IS NULL")

def downgrade():
    op.execute("UPDATE pipeline SET priority=NULL WHERE priority='high'")  # 回填不可精确逆推，记档
```

（文件头 revision/down_revision/消息按既有迁移文件格式；对齐 b7c4e1a9d2f3 的文件结构。）

- [ ] **Step 4: 跑测试确认通过**

Run: 同 Step 2。Expected: OK

- [ ] **Step 5: dev 库应用迁移**

Run: `bash -c 'set -a; source .env.local; set +a; PATH=.venv/bin:$PATH python myapp/bin/myapp db upgrade'`
Expected: 无错；`... db current` 显示 `c3d4e5f6a7b8`。dev 库存量 pipeline 行 priority 全部非 NULL（用 usql 抽查：`SELECT COUNT(*) FROM pipeline WHERE priority IS NULL;` == 0）。

---

### Task 6: service_pipeline 模板目录对齐 run 契约 + 参数化路由

**Files:**
- Modify: `myapp/views/view_service_pipeline.py:490-720`（template_list 改造）
- Test: `myapp/test_service_pipeline_template.py`

**Interfaces:**
- Produces: `template_list(self, service_pipeline_id=None)`（双路由 `/template/list/` 与 `/template/list/<service_pipeline_id>`，id 不改变内容）；目录分组 key：`'endpoint'`（含 template_name `'mq'`、`'gateway'`）、`'逻辑节点'`、`'功能节点'`（后两组内容不动）；mq 模板 templte_ui_config 保留 kafka 四参数（topic/consumer_num/bootstrap_servers/group）。

- [ ] **Step 1: 写失败测试 `myapp/test_service_pipeline_template.py`**

```python
import unittest
from types import SimpleNamespace
from flask import g
from myapp import app, appbuilder
from myapp.views.view_service_pipeline import Service_Pipeline_ModelView_Api


def _template_list(sp_id=None):
    view = next(v for v in appbuilder.views if isinstance(v, Service_Pipeline_ModelView_Api))
    with app.test_request_context('/service_pipeline_modelview/api/template/list/'):
        g.user = SimpleNamespace(username='tester')
        ret = view.template_list(sp_id)
        return ret.get_json()


class TestServicePipelineTemplate(unittest.TestCase):
    def test_endpoint_group_and_template_names(self):
        data = _template_list()
        self.assertIn('endpoint', data['templte_list'])
        names = [t['template_name'] for t in data['templte_list']['endpoint']]
        self.assertIn('mq', names)
        self.assertIn('gateway', names)
        self.assertNotIn('kafka', names)
        self.assertEqual(data['template_group_order'][0], 'endpoint')

    def test_mq_keeps_kafka_params(self):
        data = _template_list()
        mq = next(t for t in data['templte_list']['endpoint'] if t['template_name'] == 'mq')
        params = set(mq['templte_ui_config']['shell'].keys())
        self.assertLessEqual({'topic', 'consumer_num', 'bootstrap_servers', 'group'}, params)

    def test_other_groups_untouched(self):
        data = _template_list()
        self.assertIn('逻辑节点', data['templte_list'])
        self.assertIn('功能节点', data['templte_list'])

    def test_parameterized_route_same_content(self):
        self.assertEqual(_template_list(), _template_list(sp_id='12345'))


if __name__ == '__main__':
    unittest.main()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/test_service_pipeline_template.py'`
Expected: FAIL —— 分组 key 是 `__('入口')`（中文），无 'endpoint'/'mq'/'gateway'

- [ ] **Step 3: 实现**

- `template_list` 方法签名改 `def template_list(self, service_pipeline_id=None)`，并加第二个装饰器 `@expose("/template/list/<service_pipeline_id>")`（id 参数不参与内容构造——与 etl 的 `template_list(etl_pipeline_id=None)` 形态一致）。
- 分组 key `__("入口")` → `"endpoint"`；`template_group_order` 列表首项同步改 `"endpoint"`。
- kafka 模板 `template_name` `__("kafka")` → `"mq"`；label 维持 `__("kafka")`、describe 维持；四参数结构原样保留。
- endpoint 组新增 gateway 模板条目（template_name `'gateway'`、label `__("gateway")`、describe「同步网关构建未实现（L2）」、templte_ui_config `{"shell": {}}`、其余字段对齐 mq 条目形态）。

- [ ] **Step 4: 跑测试确认通过**

Run: 同 Step 2。Expected: OK（4 tests）
另：`bash -c 'set -a; source .env.local; set +a; .venv/bin/python -m py_compile myapp/views/view_service_pipeline.py'`。

---

### Task 7: service_pipeline config 加固 + web 入口 + 菜单启用

**Files:**
- Modify: `myapp/views/view_service_pipeline.py:433-488`（pipeline_config：POST 权限+类型校验；jump_button 替换）
- Modify: `myapp/views/view_service_pipeline.py:374-387`（web() redirect 改 visionPlus scenes；需补 `import urllib.parse`）
- Modify: `myapp/views/home.py:427-434`（model_observability 解注释 + `disable: True` → `False`）
- Test: `tests/shelved_revival_check.py`（本任务创建，集成 TDD——对 dev 后端跑）

**Interfaces:**
- Consumes: Task 6 的模板目录（编辑器加载模板）；`g.user`/`pipeline.created_by.username`/`pipeline.config`/`pipeline.dag_json`。
- Produces: POST `/config/<id>` 非 dict 请求体或越权（非 creator 非 admin）→ `jsonify({status:-1, message:...})`；`web/<id>` 302 到 `/frontend/showOutLink?url=<quoted visionPlus url>`；菜单出现非 disable 的 model_observability。

- [ ] **Step 1: 写失败集成检查 `tests/shelved_revival_check.py`**

按 `tests/phase1_dataset_check.py` 的会话/登录模式（复用 `tests/phase1_env.py` 的工具，若签名不适用按该文件模式内联），用例：

```
section A 菜单：GET /myapp/menu → 找到 name=='model_observability' 条目 → disable 不为 True，
         url=='/service_pipeline_modelview/api/'，menu_type=='api'
section B 建流：POST /service_pipeline_modelview/api/ 创建一条（name=shelved-check-<ts>，describe，
         project 取既有项目组，images 任意合法值）→ 201/200，记 id
section C config GET：GET /service_pipeline_modelview/api/config/<id> → status==0，
         含 dag_json/config/pipeline_ui_config 字段；pipeline_jump_button 中
         「监控」action_url=='/service_pipeline_modelview/api/web/monitoring/<id>'
         且「pod」action_url=='/service_pipeline_modelview/api/web/pod/<id>'
section D config POST 合法：POST {config:{}, dag_json:{'n1':{template-group:'endpoint',
         template:'mq', label:'x', location:[100,100], task-config:{}}}} → 200 status==0；
         再 GET 断言 dag_json 含 n1
section E 坏 body：POST {config:'不是dict', dag_json:123} → status==-1（非崩溃 500）
section F 越权：以第二个非 admin 账号（dev 有多账号则用之；否则用 auth 失败路径记档跳过并显式
         标注 SKIPPED-需双账号）POST 同 id → status==-1
section G web 入口：GET /service_pipeline_modelview/api/web/<id> → 302，
         Location 以 /frontend/showOutLink?url= 开头且包含 scenes=service_pipeline 与 pipeline_id=<id>
section H 模板路由：GET /service_pipeline_modelview/api/template/list/<id> → 200，
         templte_list 含 'endpoint' 组与 'mq'/'gateway'
清理：DELETE /service_pipeline_modelview/api/<id>
```

- [ ] **Step 2: 跑确认失败（需 dev 后端运行）**

Run: `bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/shelved_revival_check.py'`
Expected: FAIL —— A（菜单不存在）、C（jump_button 为空 action_url 资源查看）、E（现状不校验直接落库）、G（现状返回 vision link.html 而非 302 visionPlus）

- [ ] **Step 3: 实现**

- `pipeline_config` POST 分支开头补（对齐 etl :285-290 模式）：

```python
            if g.user.username != pipeline.created_by.username and not g.user.is_admin():
                return jsonify({"result": {}, "message": __("只有创建者或管理员可修改"), "status": -1})
            if not isinstance(data.get('config', {}), dict) or not isinstance(data.get('dag_json', {}), dict):
                return jsonify({"result": {}, "message": __("config 与 dag_json 必须为 dict"), "status": -1})
```

- `pipeline_jump_button` 列表替换为两个真实端点（「监控」→ web/monitoring/<id>、「pod」→ web/pod/<id>，icon 沿用既有 svg），删除 action_url 为空的「资源查看」。
- `web()` 改为（对齐 view_etl_pipeline.py:460-461）：

```python
        url = '/static/appbuilder/visonPlus/index.html?scenes=service_pipeline&&pipeline_id=%s' % service_pipeline_id
        return redirect('/frontend/showOutLink?url=%s' % urllib.parse.quote(url, safe=""))
```

- 文件头 import 区补 `import urllib.parse`。
- home.py:427-434 解注释，`"disable": True` → `"disable": False`（name/title/icon 原样保留）。

- [ ] **Step 4: 跑确认通过（flask 热重载生效后重跑）**

Run: 同 Step 2。Expected: 各 section 全绿（F 若 SKIPPED 须显式打印，不得静默）。
另：单测回归——Task 6 的测试再跑一遍（config 改动不影响模板目录）+ `-m py_compile`。

---

### Task 8: 全量集成验证 + 前端走查

**Files:**
- Modify: `tests/shelved_revival_check.py`（追加 section）
- 无产品代码新改动（本任务是验证与如实报告）

**Interfaces:**
- Consumes: Task 1-7 全部产出。

- [ ] **Step 1: 追加集成 section（先写，跑失败或按现状记录）**

```
section I GPU 收敛：以非 admin 账号 POST /task_modelview/api/ 创建任务（取 dev 库第一个
         job_template 与其 project，resource_gpu='20'，其余必填最小化）→ 响应或 DB 行的
         resource_gpu=='8'；失败则如实输出错误全文（不静默跳过）
section J priority：PUT /pipeline_modelview/api/<既有pipeline_id> body 含 priority:'low' → 200；
         PUT priority:'banana' → 报错非 200（MyappException）；随后 import make_workflow_yaml
         以该行构造 CRD 断言 spec.priority==10
section K 全部应用：GET /model_market/all/api/ → 200 且响应 list_ui_type=='card'
```

- [ ] **Step 2: 跑全量脚本**

Run: `bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/shelved_revival_check.py'`
Expected: A-K 全绿（SKIPPED 项显式）。任何失败输出原始错误。

- [ ] **Step 3: 浏览器走查（chrome-devtools，dev server 已起 :3000/:3001/:3002）**

- 主前端 :3000：菜单出现「模型可观测」「全部应用」；「全部应用」渲染卡片列表（同视觉市场形态）。
- visionPlus :3002：`/frontend/showOutLink?url=/static/appbuilder/visonPlus/index.html?scenes=service_pipeline&&pipeline_id=<id>` 打开 → 模板树显示 endpoint/逻辑节点/功能节点 → 拖 mq 节点 → 参数表单呈现四参数 → 保存 → 重开节点与位置保持（走查发现 scenes 特定分支或空参数渲染问题：如实记录并最小源码修复评估，bundle 不重建）。
- vision :3001：打开既有 pipeline → 设置面板「调度优先级」下拉可选 high/low 并保存（PUT 生效）。

- [ ] **Step 4: 回归 + 交付报告**

- 单测全量：`.venv/bin/python myapp/test_max_task_gpu.py myapp/test_beat_schedule.py myapp/test_home_menu.py myapp/test_pipeline_priority.py myapp/test_migration_backfill_priority.py myapp/test_service_pipeline_template.py`（各自 env 包裹）。
- 既有测试无回归：跑 `myapp/test_dataset_files.py`、`myapp/test_sqllab_query_exec.py`（抽样本仓库既有测试确认未破坏）。
- 交付说明列出：改动文件清单（含双写文件）、六项验证结果、SKIPPED/失败项原文、bundle 未重建声明（vision/visionPlus 源码改动待 WIP 落库后重建）。

---

## Self-Review 结论

- **Spec 覆盖**：设计 §4.1→Task 1、§4.2→Task 3、§4.3→Task 3、§4.4→Task 2、§4.5→Task 4+5、§4.6.1→Task 7、§4.6.2→Task 7、§4.6.3→Task 6+7、§5 验证表→Task 8；§1/§6 为记档无代码任务。无缺口。
- **类型一致**：`check_resource_gpu(resource_gpu, src_resource_gpu=None)`、`PRIORITY_MAP`、`template_list(self, service_pipeline_id=None)`、迁移 revision 'c3d4e5f6a7b8' 在各任务间引用一致。
- **Review Focus 五项**均有对应测试（Task 5 / Task 6 / Task 7 / Task 1 / Task 4+8）。
- **比例**：计划以签名+断言为主，无函数体转写；最重的 Step（Task 7 实现）为三段短代码块，均非测试可推导的算法。

## 第二批候选 Backlog（待用户裁决，未起始）

> 追加于 2026-12-16 本轮核查。以下项在首批六项全部闭环后，由用户裁决是否推进；裁决记录见 spec §1.2 / §7。

### Backlog A：ETL 三调度引擎提交/删除空壳（spec §1.2 新增行）

- **问题**：ETL 流水线 `workflow` 三选一（airflow/dolphinscheduler/azkaban）但仅模板列表有实现。`submit_pipeline` 只 `return ("", host+"/code?dag_id=...")` 不真正调度（airflow:976-984）；`delete_pipeline` 直接 `pass` 不删远程任务（airflow:986-989）。用户点列表页「提交」→ `submit_etl_pipeline` → redirect 到硬编码腾讯内网 `*.oa.com` 链接，调度平台从未接到任务 = 假成功（工程铁律 11/12 反模式）。
- **依赖外部事实**：正确修复取决于用户环境是否有真实 Airflow/Azkaban/DolphinScheduler 集群及接入凭证。本机 dev 无，无法闭环验证运行链路。
- **待裁决选项**：
  1. **按钮置灰防假成功**（对齐 spec §4.6「编辑器不提供运行按钮」先例）：`pipeline_run_button` 在无真实集群时不渲染「提交」/或 render 时标注「调度后端未接入」。最小改动、消除误导、不依赖外部集群即可交付验证。
  2. **独立立项补实现**：对齐真实调度平台 REST 契约（airflow stable API / azkaban AJAX API / dolphinscheduler open api），需要外部集群联调，属功能开发。
  3. **维持现状记档**：若本环境永远不接 ETL 调度平台（由 vision 流水线/Argo 承载调度），则保留模板编排价值、明示运行不可用。
- **未起始**：不做任何 ETL 代码改动，待用户裁决。
