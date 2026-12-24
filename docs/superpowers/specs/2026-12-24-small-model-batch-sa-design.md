# 小模型域 批次 S-A（S7+S4+S5）设计

> 日期：2026-12-24。依据：`docs/功能核查/11-缺口需求设计/02-小模型.md` S7/S4/S5（已用户确认）。无人值守推进（用户「继续」+「以合理性设计为原则」）。
> 批次划分：平台层先行——S7（结果可视化）与 S4（端口）是 S3 超参搜索验收的前置（官方文档明载 NNI 消费 PORT1、`/metric.json` 消费平台 echart），S5 是通用控件层。S1/S2 算子自研与 S3 留后续批次。

## 1. 意图

补齐 ML/DL 训练主旅程的三个平台断点：① 训练结果（metric）在平台内看不到（S7）；② pipeline 节点无法暴露端口，NNI WebUI 类临时服务不可达（S4）；③ 大 choice 参数与项目组参数在编排界面没有对应控件（S5）。

## 2. 目标 / 非目标 / 反目标

**目标**
- S7：任务声明的输出 artifact 被 Argo 收集；节点详情「结果可视化」tab 对非空 metric 渲染 echart。
- S4：`HostNetwork=true` 的模板在 pipeline 节点获得 hostPort + PORT1/PORT2 环境变量 + 容器端口声明 + 节点详情访问 URL。
- S5：vision 编排界面支持 `item_type: select2`（多选逗号分隔）与 `item_type: project`（项目组下拉 + 后端存在性校验）。

**非目标**：模型指标/数据集可视化预览（维持商业版提示）；单任务形态的端口访问入口（S4 聚焦 pipeline 形态，单任务先例只有 env 注入）；模板算子的 Airflow 调度（S3 批次）。

**反目标**：不产出 metric 的节点因 artifact 声明而失败；非法配置静默丢弃；端口冲突静默共用。

## 3. 约束与裁决（my calls）

- **metric artifact 走 `task.outputs` 显式声明，不全局固定声明**（关键裁决）：Argo 对「声明但未产出」的 artifact 让节点 Failed——若给所有 pipeline 节点固定声明 `metric: /metric.json`，不产出 metric 的算子全部失败。`view_pipeline.py:292` 的 `file_outputs` 解析后从未使用（死代码）正是这条链的产出端断点；接线为 `{artifact名: 容器内路径}` → `outputs.artifacts: [{name, path}]`，未声明的节点行为不变（artifacts 空）。main-logs 无需声明（controller 已 `archiveLogs: true`）。
- **S7 tip 文案收窄**：现状「仅商业版支持任务结果、模型指标、数据集可视化预览」在任务结果恢复后失实 → 改为只保留「模型指标、数据集可视化预览」（需求设计明载维持商业版提示的部分）。
- **S4 键名 `HostNetwork` 帕斯卡拼写**：对齐 `view_task.py:416` 既有先例（需求设计明载不自创小驼峰——同语义两个键会让模板在单任务/pipeline 两形态间不通用）。
- **S4 hostPort 分配种子**：单任务先例用 `task.run_id` 哈希；pipeline 节点无 run_id → 用 `workflow_name + task_name` 哈希（节点内稳定且任务间区分）。同流水线内端口碰撞 → 显式报错（需求设计条款，不静默共用）。
- **S5 select2 值形态**：`item_type: select2` + `type: str`，值逗号分隔（官方 opencompass `--datasets` 文字契约；本仓库无 schema 先例——opencompass 属模型域未来算子）。实现为受控多选 Dropdown（现 `type:'list'` 分支 555 行注释自认 `selectedKeys` 无效，select2 不继承该缺陷）。
- **S5 project 值语义 = 项目组 name**：项目组 = `Project.type='org'`（`/project_modelview/org/api` 既有端点，vision `api.project_modelview()` 已在库）；只做控件层 + 存在性校验（需求设计裁决，值语义归算子自定义）。
- **S5 后端校验点**：task 保存链路（`view_task` pre_add/pre_update）读 `job_template.args` schema，定位 `item_type=project` 的参数，值须是存在的 org name，否则显式报错。

## 4. 实现设计

### 4.1 S7 产出端（view_pipeline.make_container_template）

- `file_outputs` 校验：非空必须是 dict（{str: 非空 str}），否则 `raise ValueError('<task> 的 outputs 声明非法: …')`（快速失败）；空/None → `artifacts: []`（不变）。
- `outputs.artifacts = [{'name': k, 'path': v} for k, v in file_outputs.items()]`（s3 走 controller 默认 artifactRepository：minio `mlpipeline`，已配置）。
- 文档契约：`task.outputs = '{"metric": "/metric.json"}'` → 节点详情 `metric_key` 可读。

### 4.2 S7 渲染端（view_workflow 节点详情 tab7）

- `metric_content` 非空：`json.loads` 成功 → 追加 `{'groupName': '任务结果', 'groupContent': {'value': metric_content, 'type': 'echart'}}`；`json.JSONDecodeError` → 追加显式错误项（`type: 'text'`，文案含解析错误与 metric path），**不回退示例**。
- 空 → 维持既有示例列表（不变）。
- tip 文案改为「提示：模型指标、数据集可视化预览为商业版能力」。

### 4.3 S4（view_pipeline.make_container_template + view_workflow 节点详情）

- `host_network = json.loads(task.job_template.expand or '{}').get('HostNetwork', False)`。
- true 时：`hostPort = 40000 + 2*(sha256(workflow_name + task_name) % 1000)` → `core.get_not_black_port(hostPort)` 取 `[1]`/`[2]`（对齐 view_task）；端口登记集合（同流水线内已分配）冲突 → `raise RuntimeError('端口分配冲突: …')`。
- env 追加 `PORT1`/`PORT2`；`container.ports = [{'containerPort': p1, 'hostPort': p1}, {'containerPort': p2, 'hostPort': p2}]`。
- 访问入口：节点详情 tab1 map 增 `port url`（`http://<node.status.hostIP>:<PORT1>`；hostIP 缺失/未调度 → 显式「未调度」文案，不造假 URL）。hostIP 取自 Argo node status（实现时核实字段名）。

### 4.4 S5（vision Model/index.tsx + view_task 校验）

- `item_type === 'select2'` 分支（置于 select-input 分支前）：受控多选 Dropdown，options=choice，值 `join(',')`。
- `item_type === 'project'` 分支：挂载时 `api.project_modelview()` 拉项目组列表，单选 Dropdown（value=name）；加载失败显式提示（不静默空下拉）。
- 后端 `view_task` pre_add/pre_update：遍历 `job_template.args`，对 `item_type=project` 的参数校验值 ∈ `{Project.name | type='org'}`，否则 raise。

### 4.5 测试

- 后端单测：`myapp/tests/views/test_pipeline_outputs_ports.py`（S7 产出端三分支 + S4 分配/ports/env/冲突/回归）+ `myapp/tests/views/test_workflow_metric_render.py`（S7 渲染三分支）+ `myapp/tests/views/test_task_project_arg.py`（S5 校验两分支）。
- 前端：vision `npx tsc --noEmit`（无 jest 基建记档）。
- 集成：k8s 真跑节点（HostNetwork 节点读 `os.environ['PORT1']` + metric artifact 出图）——dev 集群不可用时记档 SKIP 并说明。

## 5. 验收（对齐需求设计原文）

- S7：产出 metric.json 的任务节点详情出图；无 metric 任务维持现状不回归。
- S4：HostNetwork=true 节点容器可见端口声明、任务内 `os.environ['PORT1']` 可读、节点详情有访问 URL；false 模板行为不变。
- S5：select2 多选值逗号分隔提交；project 下拉可选项目组、非法值后端拒绝。

## 6. 遗留给计划

- Argo node status 的 hostIP 字段名实机核实。
- k8s dev 集群可用性探测（决定集成档位）。
- S7 后续（S3 批次）：nni/ray 的 `/metric.json` 平行坐标图直接复用本批渲染端。
