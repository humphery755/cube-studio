# 小模型域 批次 S-A（S7+S4+S5）实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** 打通任务 metric 产出→Argo artifact→节点详情 echart 渲染链（S7）；pipeline 节点 HostNetwork 端口暴露与访问入口（S4）；编排界面 select2/project 控件与后端校验（S5）。
**Architecture:** view_pipeline.make_container_template 激活 file_outputs 死代码为 Argo outputs.artifacts + 读 expand.HostNetwork 注入端口；view_workflow 节点详情消费 metric_content 渲染 echart、展示 port url；vision Model/index.tsx 增 select2/project 两控件分支；view_task.task_args_check 增 project 存在性校验。
**Tech Stack:** Flask/FAB + Argo workflow CRD + React(vision, Fluent UI Dropdown)。
**Spec:** `docs/superpowers/specs/2026-12-24-small-model-batch-sa-design.md`

## Global Constraints

- 不产出 metric 的节点行为零变化（artifact 只在 task.outputs 显式声明时接线）。
- 非法配置快速失败显式报错（outputs 非法 dict / 端口冲突 / project 不存在），禁静默丢弃。
- HostNetwork 键名帕斯卡拼写（对齐 view_task.py:416 先例）；hostPort 复用 `core.get_not_black_port`。
- 后端测试跑法：`bash -c 'set -a; source .env.local; set +a; PYTHONPATH=. .venv/bin/python -m unittest discover -s myapp/tests/views -t myapp/tests/views'`（或逐文件直跑）。
- 前端：`cd myapp/vision && npx tsc --noEmit`（无 jest 基建）。

## Review Focus

1. **声明 artifact 但算子不产出文件** → 节点 Failed（Argo 语义）——设计已规避（显式声明制）；测试锚「未声明节点 artifacts 恒空」。
2. **metric_content 是合法 JSON 但非 echart option 形态**（如 `[1,2]`）——渲染端只做 JSON 合法性校验，形态由 echart 运行时处理（非法 option 图表空白属内容问题非平台缺陷）。
3. **同流水线两任务哈希撞端口** → 显式 RuntimeError（不静默共用）。
4. **HostNetwork=true 但集群禁用 hostPort**（安全策略）→ pod 创建失败是基础设施系统错误，快速失败即正确行为（平台侧不做降级）。
5. **select2 提交值含逗号前后空格** → join(',') 前不 trim 会带脏字符——提交前逐项 trim。

---

### Task 1: S7 产出端——file_outputs 接线为 Argo artifacts

**Files:**
- Modify: `myapp/views/view_pipeline.py`（make_container_template，~292 行解析处与 ~398 模板处）
- Test: `myapp/tests/views/test_pipeline_outputs_ports.py`（新）

**Interfaces:**
- Consumes: `task.outputs`（JSON 字符串，`{"artifact名": "容器内路径"}` 或空）
- Produces: 容器模板 `outputs.artifacts = [{'name': str, 'path': str}]`；非法声明 `raise ValueError`

- [ ] Step 1: 失败测试：①outputs='{"metric": "/metric.json"}' → artifacts 含 `{'name': 'metric', 'path': '/metric.json'}`；②outputs='' 或 None → `[]`；③outputs='[1]' / '{"m": 123}' / '{"m": ""}' → ValueError（含 task 名与原因）。渲染逻辑提取为模块级纯函数 `build_output_artifacts(outputs_json, task_name)`（view_pipeline.py 新增，可独立单测 + make_container_template 内部消费）。
- [ ] Step 2: RED 验证（函数不存在）。
- [ ] Step 3: 实现 `build_output_artifacts(outputs_json, task_name)`（校验 dict{str:非空str}，ValueError 显式文案）+ make_container_template 内 `"artifacts": build_output_artifacts(task.outputs, task.name)`（替换死代码 file_outputs 的解析处）。
- [ ] Step 4: GREEN + views 回归。
- [ ] Step 5: commit `feat: pipeline 任务输出声明接线为 Argo artifacts(S7)`

### Task 2: S7 渲染端——节点详情 metric echart

**Files:**
- Modify: `myapp/views/view_workflow.py`（tab7 区，~756-800）
- Test: `myapp/tests/views/test_workflow_metric_render.py`（新）

**Interfaces:**
- Consumes: `metric_content`（get_minio_content 已拉取的字符串）
- Produces: tab7 追加项——合法 JSON：`{'groupName': '任务结果', 'groupContent': {'value': <原文>, 'type': 'echart'}}`；非法：`{'groupName': '任务结果', 'groupContent': {'value': '<错误文案: 解析异常+metric path>', 'type': 'text'}}`；空：不变（既有示例）。

- [ ] Step 1: 失败测试：合法 option JSON → 返回项 type='echart' 且 value 原文；`'not-json{'` → 含「解析」字样的 text 项；None/'' → 空列表（既有示例分支不动）。渲染函数提取为模块级 `metric_render_items(metric_content, metric_key)`（view_workflow.py 新增）。
- [ ] Step 2: RED。
- [ ] Step 3: 实现 metric_render_items + tab7 接线（metric_content 非空时 extend）+ tip 文案改「提示：模型指标、数据集可视化预览为商业版能力」。
- [ ] Step 4: GREEN + 回归。
- [ ] Step 5: commit `feat: 节点详情任务结果 echart 渲染恢复(S7)`

### Task 3: S4——pipeline 节点 HostNetwork 端口

**Files:**
- Modify: `myapp/views/view_pipeline.py`（make_container_template + 外层端口登记）
- Modify: `myapp/views/view_workflow.py`（节点详情 tab1 map 增 port url）
- Test: `myapp/tests/views/test_pipeline_outputs_ports.py`（Task 1 文件追加）

**Interfaces:**
- Consumes: `job_template.expand.HostNetwork`（bool，帕斯卡）；`core.get_not_black_port`
- Produces: 端口分配纯函数 `alloc_host_ports(workflow_name, task_name, taken)` → `(port1, port2)`（sha256 哈希基，撞 taken 显式 RuntimeError）；模板 container.ports/env；节点详情 `port url` 字段。

- [ ] Step 1: 失败测试：`alloc_host_ports('wf', 'task-a', set())` 返回 (p1, p2) 且 p1/p2 相邻、p1 落在 40000+2*(hash%1000) 形态；`alloc_host_ports('wf', 'task-b', {已占用两端口})` → RuntimeError 含「端口分配冲突」；expand 无键 → 模板 ports 仍 `[]` 且 env 无 PORT1；expand `{"HostNetwork": true}` → 模板 ports 含 containerPort=hostPort 两项、env 含 PORT1/PORT2；tab1 的 port url：node status hostIP 存在 → `http://<ip>:<port1>`，缺失 → 「未调度」。
- [ ] Step 2: RED。
- [ ] Step 3: 实现 `alloc_host_ports`（view_pipeline.py 模块级纯函数）+ make_container_template 接线（HostNetwork 读 expand 帕斯卡键；taken 集合由外层 make_pipeline_yaml 维护逐节点累积）+ view_workflow 节点详情（node_detail_config 增 host_ip/port_url，tab1 map 增「port url」，仅 HostNetwork 模板节点展示）。
- [ ] Step 4: GREEN + 回归（含无 expand 模板回归）。
- [ ] Step 5: commit `feat: pipeline 节点 HostNetwork 端口暴露与访问入口(S4)`

### Task 4: S5 后端——project 参数存在性校验

**Files:**
- Modify: `myapp/views/view_task.py`（task_args_check 追加段）
- Test: `myapp/tests/views/test_task_project_arg.py`（新）

**Interfaces:**
- Consumes: `item.args`（dict）、`item.job_template.args`（schema dict）、`Project`（type='org'）
- Produces: `validate_project_args(task_args, job_args, org_names)` → 非法 raise MyappException（文案含参数名与非法值）；合法无返回。

- [ ] Step 1: 失败测试：schema 含 `{'type': 'str', 'item_type': 'project'}` 参数、args 值 ∉ org_names → raise 含参数名；值 ∈ → 通过；schema 无 project 参数 → 恒通过；args 值为空 → 通过（可选参数不强制填）。
- [ ] Step 2: RED。
- [ ] Step 3: 实现纯校验函数（org_names 注入，db 查询在 task_args_check 内组装：`{r[0] for r in db.session.query(Project.name).filter_by(type='org')}`）+ task_args_check 接线。
- [ ] Step 4: GREEN + 回归。
- [ ] Step 5: commit `feat: 任务参数 project 子类型存在性校验(S5)`

### Task 5: S5 前端——select2/project 控件

**Files:**
- Modify: `myapp/vision/src/components/FlowEditor/components/EditorBody/components/Model/index.tsx`（573 select-input 分支前插两分支）

**Interfaces:**
- Consumes: `args.item_type === 'select2' | 'project'`、`args.choice`、`api.project_modelview()`
- Produces: select2 → 受控多选 Dropdown（值 `selected.join(',')`，逐项 trim）；project → 单选 Dropdown（value=org name；加载失败 placeholder 显式「项目组加载失败」）。

- [ ] Step 1: 实现两分支（select2 受控多选：selectedKeys 传真实数组由 onChange 维护；project useEffect 拉列表 + useState options）。
- [ ] Step 2: `cd myapp/vision && npx tsc --noEmit` 过（无 jest 基建记档）。
- [ ] Step 3: commit `feat: 编排界面 select2/project 参数控件(S5)`

### Task 6: 集成验收 + 全量回归

**Files:** Create: `tests/sa_metric_port_check.py`

- [ ] Step 1: k8s 探测（dev kubeconfig load + namespace 列表）；可用则：建 demo pipeline（HostNetwork 模板节点 + outputs 声明 metric + 命令 echo option JSON > /metric.json）→ 提交 → 等 Succeeded → 断言容器内 env（命令里 `env | grep PORT1` 落日志）+ 节点详情 metric_key 非空 + port url 非空；不可用：打印 SKIP 理由记档。
- [ ] Step 2: 跑通（或 SKIP 记档）。
- [ ] Step 3: 全量回归（本计划 + 既有 views/utils/算子套件）。
- [ ] Step 4: commit `feat: S-A 平台层集成验收(S7+S4+S5)`
