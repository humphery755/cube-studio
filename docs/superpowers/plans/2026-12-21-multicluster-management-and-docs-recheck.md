# 多集群管理 Web 界面 + 功能核查重核扩充 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 新增多 K8s 集群管理 Web 界面 + API（登记/探活/kubeconfig 落盘，不落库、不自动建 configmap/watch），并以 cube-studio-docs 官方文档为权威源重核扩充 `docs/功能核查/` 全套。

**Architecture:** 两部分、有序（先 B 后 A）。Part B 复用现有多集群调度链路（项目组 `cluster` → 各模块 `K8s(project.cluster.get('KUBECONFIG'))`），仅补"管理入口"：新增 `myapp/views/view_cluster.py`（`MyappFormRestApi` + `expose_api`，读写 `conf.CLUSTERS`，kubeconfig 落盘到公共目录）+ 自定义 React 页面（经 `innerDynamicRouterConfig` 挂载）+ `home.py` 菜单。Part A 在既有 00-10 文档体系上：A1 手工更新代码证据引用与基线标注（不重跑生成器，输入丢失）、A2 以官方文档独立旁支扩充 07/02、A3 多集群记 07/02 不动 03 统计。

**Tech Stack:** Python 3.11 / Flask-AppBuilder / SQLAlchemy 1.4; React 17 + antd 4 + mobx（frontend）; Kubernetes client（`kubernetes` 库）。

**Spec:** `docs/superpowers/specs/2026-12-21-multicluster-management-and-docs-recheck-design.md`（含 §8 Builder 裁决）

## Global Constraints

- **kubeconfig 属敏感凭证**：不得入 DB、不得进前端源码、不得打印内容；后端返回探活失败标注而非吞异常（工程铁律 5/6/8/11）。
- **不新建数据库表**（决策 A）；不自动执行 configmap 重建 / watch 部署（决策：手动）。
- 新增 view 必须加入 `myapp/views/__init__.py` 触发注册，并配 `home.py` 菜单。
- 单代码文件 ≤1000 行；注释按业务语言，不写废话 docstring。
- 单元测试在 `myapp/tests/`（views 域：`myapp/tests/views/`），TDD 先行；mock kubeconfig 用临时目录，不依赖真实集群。
- `docs/功能核查/` 的 00 是 README 173 条基线，**不改**其 173 总数与 03/04 分母；官方文档新增面走独立旁支（07 doc 源小节 + 02 扩充）。
- 工作树有未提交 WIP：**不触碰、不提交、不把 WIP 编进 bundle**；只 add 本次计划产出文件。
- `conf = app.config` 全局共享同一 dict；`cluster_add` 运行时追加 `conf['CLUSTERS'][name]` 对下拉与总资源页即时可见。

## Review Focus

- **kubeconfig 内容非法/不可连**：登记后接口返回的 `reachable:false`，不得让不可达集群静默进入调度；`cluster_add` 探活失败须回滚（删已落盘文件）并报明确错误。
- **集群名非法**（含路径分隔符/空格/以 `-` 结尾/与现有冲突）：文件名是 `<name>-kubeconfig`，`py_k8s.py:56` 反向推导 `split('/')[-1].replace('-kubeconfig','')`——脏名会让 cluster_name 与配置文件不同步，须强校验。
- **非管理员调用集群接口**：`cluster_list` 可读，但 add/edit/delete 必须仅 `is_admin()`，拒绝需返回明确错误而非空结果。
- **kubeconfig 落盘目录解析**：用已有 CLUSTERS 各 KUBECONFIG 的公共目录（非 `CLUSTERS[ENVIRONMENT]`），目录不存在要 `os.makedirs`，删除目标文件前确认存在且属受控目录。
- **编辑已有集群 / 删除仍被项目组引用的集群**：删除前检查是否有项目组 expand.cluster 指向它；编辑时若 kubeconfig 变导致不可连，提示但不大幅破坏。

---

## Part B — 多集群管理代码（先做）

### Task 1: 后端 `view_cluster.py` 探活与列表 API

**Files:**
- Create: `myapp/views/view_cluster.py`
- Test: `myapp/tests/views/test_view_cluster.py`

**Interfaces:**
- Consumes: `myapp.utils.py.py_k8s.K8s(file_path)`（`py_k8s.py:45-56`，传 kubeconfig 路径自动推导 cluster_name）、`conf=app.config`、`g.user.is_admin()`（`myapp/security`）。
- Produces:
  - `myapp/views/view_cluster.py: Cluster_View(MyappFormRestApi)`, `route_base='/cluster/api'`
  - `cluster_list() -> list[dict]` 每个 `{name, host, reachable, ready, node_count, cpu_total, mem_total, gpu_total}`（`expose_api(url='/list', methods=['GET'])`）
  - `cluster_probe(name) -> dict` 单个 `{name, reachable, nodes:[{ip,ready,cpu,gpu}]}`（`expose_api(url='/probe/<cluster_name>', methods=['GET'])`）
  - 模块级纯函数 `_cluster_kubeconfig_root() -> str`（供 Task 2/3/4 复用）

- [ ] **Step 1: 写失败测试**

创建 `myapp/tests/views/test_view_cluster.py`：
```python
import tempfile, os, json
from unittest import mock
from myapp import conf

def _mk_clusters(kube_root):
    return {"dev": {"NAME":"dev","KUBECONFIG":os.path.join(kube_root,"dev-kubeconfig"),
                    "HOST":"127.0.0.1","SERVICE_DOMAIN":"s.local"},
            "prod2": {"NAME":"prod2","KUBECONFIG":os.path.join(kube_root,"prod2-kubeconfig"),"HOST":"10.0.0.2"}}

def test_cluster_list_uses_each_cluster_kubeconfig():
    with tempfile.TemporaryDirectory() as d:
        kube_root = os.path.join(d, "kc"); os.makedirs(kube_root)
        cls = _mk_clusters(kube_root)
        calls = []
        def fake_k8s(file_path=None, cluster_name=""):
            calls.append(file_path)
            k = mock.Mock()
            k.get_node = lambda **kw: [{"hostip":"1.1.1.1","status":True,"cpu":"8","gpu":"1","memory":"16Gi"}]
            return k
        with mock.patch("myapp.views.view_cluster.K8s", side_effect=fake_k8s), \
             mock.patch.object(conf, "get", side_effect=lambda k,d=None: _mk_clusters(kube_root) if k=="CLUSTERS" else d), \
             mock.patch("myapp.views.view_cluster.g") as gm:
            gm.user.is_admin.return_value = True
            from myapp.views.view_cluster import Cluster_View
            cv = Cluster_View()
            out = cv.cluster_list()
        assert len(calls) == 2  # 每个集群一个 K8s 实例
        assert len(out) == 2
        assert out[0]["name"] in ("dev","prod2") and out[0]["node_count"] == 1
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd /home/humphery/workspace/humphery755-dev/cube-studio && .venv/bin/python myapp/tests/views/test_view_cluster.py`
Expected: FAIL（`ModuleNotFoundError: myapp.views.view_cluster`）

- [ ] **Step 3: 实现 `view_cluster.py` 的 `Cluster_View.cluster_list` / `cluster_probe` / `_cluster_kubeconfig_root`**

签名如上。要点：
- `cluster_list`：遍历 `conf.CLUSTERS`，对每个集群 `K8s(cluster.get('KUBECONFIG'))` 调 `get_node()` 汇总节点数/Ready 数/CPU/内存/GPU 总量（复用 `view_total_resource.py:26-56` 的节点解析口径：`allocatable` cpu/memory、`labels gpu-type`、`status`）；连接异常捕获后置 `reachable=False` 并跳过该集群继续（不吞，单集群失败不影响列表）。
- `cluster_probe(name)`：仅对单个集群，返回节点明细 `{ip,ready,cpu,gpu}`；`name` 不存在或不可连置 `reachable=False`。
- `_cluster_kubeconfig_root()`：取 `conf.CLUSTERS` 各 `KUBECONFIG` 的 `os.path.dirname`，去重后取公共前缀目录；无可得到时回退 `conf.get('KUBECONFIG_ROOT','')` 或 `''`。

- [ ] **Step 4: 运行测试确认通过**

Run: `cd /home/humphery/workspace/humphery755-dev/cube-studio && .venv/bin/python myapp/tests/views/test_view_cluster.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
cd /home/humphery/workspace/humphery755-dev/cube-studio
git add myapp/views/view_cluster.py myapp/tests/views/test_view_cluster.py
git commit -m "feat: 多集群管理——集群列表/探活 API(view_cluster)"
```

---

### Task 2: 集群登记（add）、探活失败回滚、目录落盘

**Files:**
- Modify: `myapp/views/view_cluster.py`
- Test: `myapp/tests/views/test_view_cluster.py`

**Interfaces:**
- Consumes: `_cluster_kubeconfig_root()`（Task 1）、`K8s(file_path)`、`g.user.is_admin()`。
- Produces:
  - `cluster_add()`：`expose_api(url='/add', methods=['POST'])`。请求 JSON：`{name, host, kubeconfig}`。返回 `{ok:bool, message:str, config_manual_steps:str}`。
  - `cluster_edit()`：`expose_api(url='/edit', methods=['POST'])`，形参同 add（name 即目标）。
  - 模块级纯函数 `_cluster_kubeconfig_path(root, name) -> str`、`_validate_cluster_name(name, existing=()) -> tuple[bool, str]`。

- [ ] **Step 1: 写失败测试**

追加到 `test_view_cluster.py`：
```python
from myapp.views.view_cluster import _validate_cluster_name, _cluster_kubeconfig_path

def test_valid_name_ok():
    ok, reason = _validate_cluster_name("prod2-qa")
    assert ok and reason == ""

def test_name_with_slash_rejected():
    ok, reason = _validate_cluster_name("a/b")
    assert not ok  # 文件名注入防护

def test_name_duplicate_rejected():
    ok, _ = _validate_cluster_name("dev", existing={"dev"})
    assert not ok

def test_add_writes_file_then_probe_fail_rolls_back():
    with tempfile.TemporaryDirectory() as d:
        root = os.path.join(d, "kc"); os.makedirs(root)
        p = _cluster_kubeconfig_path(root, "newclu")
        def bad_k8s(file_path=None, cluster_name=""):
            assert file_path == p
            raise Exception("boom")
        with mock.patch("myapp.views.view_cluster.K8s", side_effect=bad_k8s), \
             mock.patch("myapp.views.view_cluster.g") as gm:
            gm.user.is_admin.return_value = True
            from myapp.views.view_cluster import Cluster_View
            cv = Cluster_View()
            res = cv._do_add({"name":"newclu","host":"10.0.0.9","kubeconfig":"dummy-config-content"}, root)
        assert res["ok"] is False
        assert not os.path.exists(p)  # 探活失败即回滚删除
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd /home/humphery/workspace/humphery755-dev/cube-studio && .venv/bin/python myapp/tests/views/test_view_cluster.py`
Expected: FAIL（`_validate_cluster_name` / `_do_add` 未定义）

- [ ] **Step 3: 实现**

- `_validate_cluster_name(name, existing=()) -> (ok, reason)`：非空；`re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9\-]*', name)`；不以 `-` 结尾；不在 `existing` 里。
- `_cluster_kubeconfig_path(root, name)`：`os.path.join(root, f"{name}-kubeconfig")`；root 目录不存在先 `os.makedirs(root, exist_ok=True)`。
- `_do_add(data, root)`（供 add/edit 复用）：`name=` 校验 → 落盘 `data['kubeconfig']` → `K8s(path)` 探活（调 `get_node` 一次）→ 失败 `os.remove(path)` 并返回 `{ok:False, message:...}` → 成功 `conf['CLUSTERS'][name]={...}` 并返回 `{ok:True, config_manual_steps:"""手动持久化步骤：在 config.py 的 CLUSTERS 补该键 + 重建 configmap kubernetes-config(infra/pipeline/automl 三 ns) + 为新集群部署 kubeflow-watch(ENVIRONMENT=该集群名)。"""}`。
- `cluster_add` / `cluster_edit`：`if not g.user.is_admin(): return {...错误}` → 调 `_do_add`。

- [ ] **Step 4: 运行测试确认通过**

Run: `cd /home/humphery/workspace/humphery755-dev/cube-studio && .venv/bin/python myapp/tests/views/test_view_cluster.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add myapp/views/view_cluster.py myapp/tests/views/test_view_cluster.py
git commit -m "feat: 多集群管理——集群登记/编辑与探活失败回滚"
```

---

### Task 3: 集群删除 + 被引用保护 + 权限闸

**Files:**
- Modify: `myapp/views/view_cluster.py`
- Test: `myapp/tests/views/test_view_cluster.py`

**Interfaces:**
- Consumes: `_cluster_kubeconfig_path`、`_cluster_kubeconfig_root`、DB `Project` 模型读 `expand.cluster`（只读引用检查）。
- Produces: `cluster_delete()`：`expose_api(url='/delete', methods=['POST'])`，请求 `{name}`，返回 `{ok, message}`。删除 kubeconfig 文件；若仍被 Project 引用则拒绝并提示先改项目组。

- [ ] **Step 1: 写失败测试**

```python
def test_delete_removes_file():
    with tempfile.TemporaryDirectory() as d:
        root=os.path.join(d,"kc"); os.makedirs(root)
        p=_cluster_kubeconfig_path(root,"old"); open(p,"w").write("x")
        with mock.patch("myapp.views.view_cluster.g") as gm, \
             mock.patch("myapp.views.view_cluster._cluster_kubeconfig_root", return_value=root), \
             mock.patch("myapp.views.view_cluster._cluster_referenced", return_value=False):
            gm.user.is_admin.return_value=True
            from myapp.views.view_cluster import Cluster_View
            cv=Cluster_View(); res=cv.cluster_delete(name="old")
        assert res["ok"] is True and not os.path.exists(p)

def test_delete_referenced_rejected():
    with mock.patch("myapp.views.view_cluster._cluster_referenced", return_value=True), \
         mock.patch("myapp.views.view_cluster.g") as gm:
        gm.user.is_admin.return_value=True
        from myapp.views.view_cluster import Cluster_View
        res=Cluster_View().cluster_delete(name="dev")
    assert res["ok"] is False
```

- [ ] **Step 2: 运行确认失败**

Run: `cd /home/humphery/workspace/humphery755-dev/cube-studio && .venv/bin/python myapp/tests/views/test_view_cluster.py`
Expected: FAIL

- [ ] **Step 3: 实现**

- `_cluster_referenced(name) -> bool`：查 DB 中 `Project`（`type=='org'`）的 `expand`，`json.loads(...).get('cluster')==name` 任一命中即 True（只读，`db.session.query(...)`）。导入 `myapp.models.model_team.Project`。
- `cluster_delete`：非管理员拒绝；`_cluster_referenced` 则拒绝并提示；否则 `_cluster_kubeconfig_path(root,name)` 存在则 `os.remove`。

- [ ] **Step 4: 运行确认通过**

Run: `cd /home/humphery/workspace/humphery755-dev/cube-studio && .venv/bin/python myapp/tests/views/test_view_cluster.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add myapp/views/view_cluster.py myapp/tests/views/test_view_cluster.py
git commit -m "feat: 多集群管理——集群删除与被项目组引用保护"
```

---

### Task 4: 注册 view + home.py 菜单

**Files:**
- Modify: `myapp/views/__init__.py`、`myapp/views/home.py`
- Verify: 手动确认注册无 import 错误。

**Interfaces:**
- Consumes: `Cluster_View`（Task 1-3）。
- Produces: 菜单项「集群管理」（管理员），`url='/cluster/api/'`，`menu_type` 对齐现有资源页 api 类型。

- [ ] **Step 1: 在 `myapp/views/__init__.py` 加 import**

确认 `Cluster_View` 被 import（`from .view_cluster import Cluster_View`），触发 `appbuilder.add_api(Cluster_View)`（在 view_cluster.py 末尾）。

- [ ] **Step 2: 在 `home.py` 加管理员菜单**

参考 `home.py:627-650`「机器资源/资源配置(管理员)」style，新增菜单项 name、标题「集群管理」、url 指 `/cluster/api/`，带管理员条件。运行语法检查：
Run: `cd /home/humphery/workspace/humphery755-dev/cube-studio && .venv/bin/python -c "import myapp.views; print('ok')"`（或对 home.py `py_compile`）
Expected: 无 import/语法错误

- [ ] **Step 3: 提交**

```bash
git add myapp/views/__init__.py myapp/views/home.py
git commit -m "feat: 注册集群管理 view 与管理员菜单"
```

---

### Task 5: 前端定制页面 + 路由挂载

**Files:**
- Create: `myapp/frontend/src/pages/ClusterManage/ClusterManage.tsx`、`myapp/frontend/src/pages/ClusterManage/index.ts`
- Modify: `myapp/frontend/src/routerConfig.tsx`（`innerDynamicRouterConfig` 加一条）
- Test: `tsc --noEmit` 类型检查。

**Interfaces:**
- Consumes: `/cluster/api/list|probe|add|edit|delete` 接口（Task 1-3 后端 JSON 结构）。
- Produces: 路由 key `cluster_manage`，path `/clusterManage`，title「集群管理」。

- [ ] **Step 1: 编写页面组件**

`ClusterManage.tsx`：集群列表表格（antd Table，列：名称/HOST/节点数/算力汇总(CPU 内存 GPU)/健康状态 tag），「新增」按钮弹出 Modal（Form：name input + host input + kubeconfig textarea，必填），「编辑」「删除」行内按钮（删除用 Popconfirm），「探活」展开或按钮拉 `cluster_probe` 显示节点明细。调用封装在组件内的 `request`（对齐现有 `src/utils/` 的请求工具，或 `ADUGTemplate` 同款 fetch 封装）。新增成功 toast 显示 `config_manual_steps` 手记指引。

- [ ] **Step 2: 挂载路由**

在 `routerConfig.tsx` 的 `innerDynamicRouterConfig` 加：
```ts
{
    path: '/clusterManage', title: '集群管理', key: 'cluster_manage',
    icon: '', menu_type: 'innerRoute', isCollapsed: true,
    element: lazy2Compont(() => import("./pages/ClusterManage/ClusterManage"))
}
```

- [ ] **Step 3: 类型校验通过**

Run: `cd myapp/frontend && npx tsc --noEmit`（若 tsc 因项目整体 pre-existing 错误干扰，则对该组件单独 `tsc` 或用跑通现有构建定位；优先 `--noEmit` 全量并只保证本次新增无新错）
Expected: 无本次新增的类型错误

- [ ] **Step 4: 提交**

```bash
git add myapp/frontend/src/pages/ClusterManage/ myapp/frontend/src/routerConfig.tsx
git commit -m "feat: 多集群管理前端页面与路由"
```

---

### Task 6: 全局集成验证（Part B 收口）

**Files:** 无新增（验证前面所有产出）
**Verify:** 冒烟；测试环境无法启动则单测全绿 + import 成功即达标（标注未做运行时冒烟）。

- [ ] **Step 1: 跑全部 Part B 单测**

Run: `cd /home/humphery/workspace/humphery755-dev/cube-studio && .venv/bin/python myapp/tests/views/test_view_cluster.py`
Expected: 全 PASS

- [ ] **Step 2: 后端整体 import / 注册冒烟**

Run: `cd /home/humphery/workspace/humphery755-dev/cube-studio && .venv/bin/python -c "from myapp import app, appbuilder; from myapp.views.view_cluster import Cluster_View; print([r.rule for r in app.url_map.iter_rules() if 'cluster' in r.rule])"`
Expected: 打印包含 `/cluster/api/list|probe|add|edit|delete` 的路由。若无法启动 flask（缺 DB），则以单测通过 + view import 成功为达标，并标注"未做运行时冒烟"。

- [ ] **Step 3: 提交（如 Step2 暴露问题先修；无问题则跳过 commit）**

```bash
git add myapp/views/view_cluster.py
git commit -m "feat: 多集群管理集成收口"  # 仅当有改动
```

---

## Part A — 功能核查重核扩充（后做）

### Task 7: A1 基线标注刷新 + 已补齐功能证据更新

**Files:**
- Modify: `docs/功能核查/03-缺口清单.md`、`docs/功能核查/04-README属实性报告.md`、`docs/功能核查/07-功能全集重组清单.md`、`docs/功能核查/01-核对总表/**.md`、`docs/功能核查/02-逆向需求文档/**.md`

**Goal:** 把 01/02/03/04/07 中「基于 commit a00ac22」的基线标注改为当前 commit 并注明已手工重核；把 Phase 1 后已补齐的功能（service_pipeline、ETL-Airflow、数据集、chat 等，引用当前代码证据）从 🟡/🔴 更新为 ✅/🟡。

- [ ] **Step 1: 读现状基线头与关键缺口**

读 `03-缺口清单.md`、`04-README属实性报告.md`、`07-...md` 头部与 `01-核对总表/` 各文件头，记录当前基线标注 `commit a00ac22` 出现的位置。

- [ ] **Step 2: 核对已补齐功能并更新证据**

结合 Phase 1 后的代码（`view_service_pipeline.py`、`utils/etl_airflow_client.py`、`views/__init__.py` 已注册的 view、`config.py` 新增项等），对 01/02 中仍标未/部分实现、但代码已具备证据的条目，更新结论与证据引用（`file:line — quote`）。

- [ ] **Step 3: 更新基线标注**

将 `03`/`04`/`07` 头部 `基于 cube-studio commit a00ac22` 统一改为「基于当前 working tree（<当前 HEAD commit>），已手工重核」。不改 00 的 173 总数与分类口径（Project Constraint）。

- [ ] **Step 4: 一致性自查**

Run: `grep -c "a00ac22" docs/功能核查/*.md docs/功能核查/0*/**.md`
Expected: 旧基线引用显著减少；文档头不再引用旧快照；结论分布与当前代码一致；173 条总分母不变。

- [ ] **Step 5: 提交**

```bash
git add docs/功能核查/
git commit -m "docs: 功能核查基线刷新至当前 working tree，更新已补齐功能证据"
```

---

### Task 8: A2 以官方文档为源，独立旁支扩充 07 与 02

**Files:**
- Modify: `docs/功能核查/07-功能全集重组清单.md`、`docs/功能核查/02-逆向需求文档/`（对应域）

**Goal:** 从 `cube-studio-docs/docs/` 提取 README 功能清单之外的功能面（多集群、ETL、推理大模型/LLM 网关、数据标注、AIHub、API 参考、数据库结构），逐条核对代码，新增独立旁支记录到 07 doc 源小节 + 扩充 02 对应域。

- [ ] **Step 1: 提取官方文档功能面候选**

从 `cube-studio-docs/docs/` 的「商业版与开源版功能清单.md」「多机多集群多资源组.md」「数据ETL.md」「任务流.md」「推理服务-*.md」「API参考/*」「数据库结构/*」等，列出 README 173 条清单之外的候选功能条目（去重后预计 20-40 条）。

- [ ] **Step 2: 逐条核对代码**

对每个候选，用 codegraph/grep 定位仓库实现证据（`myapp/views/view_*.py`、`job-template/`、`myapp/init/*.json`、`myapp/migrations/`），判定 ✅/🟡/🔴/🔗，记 `file:line` 证据。无法静态核实的标 ⚪。

- [ ] **Step 3: 写 07「官方文档功能面（doc 源）」小节**

新增小节，表格：`id | 结论 | 官方文档来源(doc 路径) | 条目摘要 | 代码证据`。条目 id 用 `DOC-<n>` 前缀，不与 README 的 `L<n>` 冲突。

- [ ] **Step 4: 扩充 02-逆向需求文档对应域**

在 `02-逆向需求文档/` 的多集群/ETL/推理等文件增补或新开小节，提及官方文档来源 + 代码证据，与 07 doc 源条目交叉引用。

- [ ] **Step 5: 一致性自查**

确认 00 的 173 条、03 的 A/B 分母**未变**（Project Constraint）；07 新增小节独立成段。抽查 5 条证据引用确实存在于代码（codegraph 或 grep 复核）。

- [ ] **Step 6: 提交**

```bash
git add docs/功能核查/07-功能全集重组清单.md docs/功能核查/02-逆向需求文档/
git commit -m "docs: 以官方文档为源扩充功能核查(独立旁支:多集群/ETL/推理等)"
```

---

### Task 9: A3 多集群管理入册（07/02 记档，不动 03 统计）

**Files:**
- Modify: `docs/功能核查/07-功能全集重组清单.md`、`docs/功能核查/02-逆向需求文档/02-算力调度.md`
- Verify: 03 的 A/B 统计不变。

**Goal:** 把 Part B 完成的多集群管理作为新增功能面记入 07 doc 源小节 + 02-算力调度，明确"商业版来源 + fork 已实现"。README 已有条目（L31-1/L64-1/L28-1）按代码现状在 03 如实更新。

- [ ] **Step 1: 07 doc 源小节补「多集群管理」条目**

加 `DOC-multicluster` 条目：结论 🟡 或 ✅（视登记/探活/kubeconfig 落盘/项目组集群指定的完备度），证据 → `myapp/views/view_cluster.py`（本计划产出）+ `view_team.py:276-281` + `py_k8s.py:45-56` + `view_total_resource.py:30`。

- [ ] **Step 2: 02-算力调度补充多集群管理描述**

在 `02-逆向需求文档/02-算力调度.md` 增补：调度链路(项目组 cluster → K8s(kubeconfig)) + 管理入口(view_cluster) + 手动运维(op config/py + 重建 configmap + watch) + 商业版来源标注。

- [ ] **Step 3: 03 更新 README 已有集群条目（如适用）**

`L31-1`（多 k8s 集群）若现为 🟡 且仅因边缘集群未做，则把结论细化并在备注注明"多集群调度+管理入口已实现（fork 补齐），边缘集群仍缺"；`L64-1` 若已实现则维持 ✅。**不得新增旁支进 03**。

- [ ] **Step 4: 一致性自查**

Run: 核对 03 的 A/B 栏条目数、04 属实性统计在改动前后不变（03 仅按代码现状调整 L31-1 等结论，不改变条目标记类属）。
Expected: 03 的 A/B 分母不变或仅因结论调整小幅变（如实）；不因新增旁支污染统计。

- [ ] **Step 5: 提交**

```bash
git add docs/功能核查/
git commit -m "docs: 多集群管理入册(07 doc源 + 02算力调度, 商业版来源fork已实现)"
```

---

### Task 10: A4 文档一致性校验与整体收口

**Files:** 无新增（验证 Part A 产出一致性）
**Verify:** 用 `validate_fragments.py` 与脚本口径人工对照，确保证据引用真实、173 基数未受损。

- [ ] **Step 1: 跑脚本校验 README 173 条基线**

Run: `cd /home/humphery/workspace/humphery755-dev/cube-studio && .venv/bin/python docs/功能核查/scripts/validate_fragments.py`（按 scripts 用法核对 00 的下划线计数 123/21/29 与 173 总数仍成立）
Expected: 00 的 173 总数与下划线三态计数不变（0 污染）。

- [ ] **Step 2: 抽查 Part A 证据引用真实性**

随机抽 5 条 07 doc 源/02 新增条目的 `file:line` 证据，用 `codegraph explore` 或 grep 确认文件与行存在、引文吻合。不吻合的修正或标注"静态声明"。

- [ ] **Step 3: 全量通读一致性**

通读 01/02/03/04/07 改动部分，确认：基线标注一致、结论与代码一致、无自相矛盾（如某条既标 🔴 又备注已实现）。修正发现的问题。

- [ ] **Step 4: 提交**

```bash
git add docs/功能核查/
git commit -m "docs: 功能核查重核一致性校验与收口"
```

---

## 顺序与依赖

- Task 1→2→3 是后端接口，逐步叠能力（list → add/edit/回滚 → delete/引用保护），各自独立可测。
- Task 4（注册+菜单）依赖 1-3（view_cluster 定义）。
- Task 5（前端）依赖 1-3 的接口契约，可并行于 4。
- Task 6 是 Part B 收口冒烟。
- Task 7-10 是 Part A 文档，依赖 Part B（Task 1-6）产出（Task 9 要引用 view_cluster.py）。
- 整体顺序：Task 1→2→3→4→5→6（Part B）→7→8→9→10（Part A）。

## Review Focus 映射

| Review Focus 输入 | 断言它的测试所在 |
|---|---|
| kubeconfig 非法/不可连 → 不静默进调度、add 回滚 | Task 2 `test_add_writes_file_then_probe_fail_rolls_back` |
| 集群名非法（`/`、`-` 结尾、重名）→ 文件与 cluster_name 不同步 | Task 2 `test_name_*` |
| 非管理员 → add/edit/delete 拒绝 | Task 1-3 各 `is_admin` 断言 |
| 落盘目录解析（非 ENVIRONMENT 目录、`os.makedirs`） | Task 1 `test_cluster_list_uses_each_cluster_kubeconfig` + Task 2 落盘路径 |
| 删除仍被项目组引用的集群 → 拒绝 | Task 3 `test_delete_referenced_rejected` |
| 03/04 统计不被新增旁支污染 | Task 8/9/10 一致性自查步骤 |
| 已补齐功能基线陈旧 → A1 刷新 | Task 7 证据更新 |