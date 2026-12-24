# 雪藏功能复活 · 第一批设计（低垂接线包 + service_pipeline L1）

> 日期：2026-12-16。用户裁决：从「雪藏功能清单」直接动手补闭环（方案 2：微项包 + service_pipeline L1 编排编辑闭环）；雪藏分析并入本文档（不单写 11-雪藏功能清单.md）。每项修复先做设计合理性分析（工程铁律 9）。
> 输入：两轮雪藏核查（本会话 UI 三向对齐 + 后端孤岛核查，基于当前工作树）+ `docs/功能核查/03-缺口清单.md`/`07-功能全集重组清单.md`（基线，部分结论已被本轮修正）。

## 1. 雪藏全景（两轮核查结论归档）

**口径**：功能本体在当前代码里活着、但用户够不着（无界面/入口）或流程断头（写而不读、存而不消费、调而不实现）。与 03-缺口清单的「商业版缺口」是两个视角；重叠项引用 L 编号。

### 1.1 无界面（后端在、入口无）

| 功能 | 现状与证据 | 处置 |
|---|---|---|
| service_pipeline 服务流水线 | CRUD/模型/迁移/config 列全恢复，`/config/`（view_service_pipeline.py:433-488）与 `/template/list/`（:490-720）端点**已存在**（含 kafka 全参数契约）。真实缺口：「模型可观测」菜单整块注释（home.py:427-434）；编排入口把 service_pipeline_id 当 pipeline_id 传给 vision 老编辑器（:384，ID 体系错位）；模板目录分组/模板名与 run 契约不匹配（run 判 `template-group=='endpoint'`/`template=='mq'`，目录却是 `入口`/`kafka`）；缺 `/template/list/<id>` 参数化路由；config POST 无权限校验、无 JSON 校验 | **本批 L1 改造**（§4.6） |
| AIHub 全量市场 `/model_market/all/api` | 端点注册（view_aihub.py:159-166，无分类 filter）但无菜单零入口 | **本批**（§4.3） |
| `/showData` 数据展示页 | 空壳 scaffold：组件内注释 `// some api get data`，data 恒为空串（ShowData.tsx:4-14）——无实现占位，接入口无意义 | 记档：占位保留，待数据源设计 |
| `pages/DataDiscovery` | 无路由无引用，死代码 | 记档：占位保留（不减功能原则），无产品语义不接线 |
| 标注平台菜单 | url 错挂 `/metadata_table_modelview/api/`（home.py:189-196）；Istio VirtualService 已代理 `/labelstudio/` 到外部 LabelStudio | **本批**（§4.2，修指向维持 disable） |
| disable 置灰菜单族 | llm_ingress/chat-plugin/pod/bill/recharge/resource-node/resource-store/token 三件套/storage_lease 等：后端 view 全缺（grep 仅命中 home.py），启用即 404 | 记档：占位（规划项），随 Phase 3-4 补后端时启用 |

### 1.2 流程未闭环

| 断头点 | 现状与证据 | 处置 |
|---|---|---|
| 消息推送族 | `push_admin`/`push_message` 函数体 pass 却被 40+ 处调用（project.py:25-31）——全平台通知静默无效；`push_resource_apply`/`approve` 0 调用方 + `ENABLE_TASK_APPROVE` 死键 = 审批流未接线 | 独立立项（真功能开发：webhook 通道），不进低垂批 |
| 三个 beat 任务被注释 | `task_delete_notebook`（notebook 自动清理，L48-20 开源宣称）/`task_push_workspace_size`/`task_adjust_node_resource`：任务体在（tasks/schedules.py:183/899/992），beat 永不调度（config.py:506-532）；**prod k8s 有 celery beat 部署**（install/kubernetes/cube/base/deploy-schedule.yaml:50） | **本批**（§4.4） |
| 死开关 | `ENABLE_EDGE_K8S`（被 model_notebook.py:72 消费、config 未定义恒 False）；`MAX_TASK_GPU`（core.py:1524 有读取代码，但其唯一调用链 `check_resource`（core.py:1555）全仓库零调用——**消费链是死代码**，只补键不接线=假开关） | MAX_TASK_GPU **本批补定义+接线**（§4.1，用户裁决）；ENABLE_EDGE_K8S 不补（边缘集群本体不存在，随 L31-1 处理） |
| Pipeline.priority 孤儿 | 字段在（model_job.py:205，default 'high'）但 `edit_columns` 无（view_pipeline.py:583）写不进；vision 编辑器「调度优先级」下拉 disabled（Setting/index.tsx:238-244）；Argo Workflow CRD spec 无 priority（view_pipeline.py:80-119）不下发 | **本批**（§4.5） |
| InferenceService.cronhpa / Task.resource_rdma | 写不进读不出（view 列与 deploy 均不消费） | 记档：Phase 2/5（k8s 运行时依赖） |
| MyUser 计费族字段 | coupon/voucher/bill/real_name_authentication/subaccount/balance/quota 全仓库 0 消费 | 记档：Phase 4 计费族 |
| service_pipeline 运行链路 | `build_http`（同步网关构建）与 `web_log` 方法体 pass（view_service_pipeline.py:289/390）；`build_mq_consumer` 有一半实现，command 写死的 `mq-pipeline/cube_kafka.py` 不在仓库（镜像外置） | **不进本批**（L2，§4.6.4 记档边界） |
| **ETL 三调度引擎空壳**（**本轮新增核查发现**，§1 原稿未列） | ETL 流水线 `workflow` 三选一（airflow/dolphinscheduler/azkaban，view_etl_pipeline.py:160），`template_list`/`submit_etl_pipeline`/`pre_delete` 经 `importlib` 动态实例化对应类（:213/349/375/420）。但三类的 `submit_pipeline` **不真正调度**，仅返回 `("", host+"/code?dag_id=...")` 跳转链接（airflow:976-984，azkaban/dolphin 同构）；`delete_pipeline` 直接 `pass`（不删远程调度）（airflow:986-989）。空壳方法被真实调用：提交按钮 `action_url=/etl_pipeline_modelview/api/submit_etl_pipeline/<id>`（airflow:962 起 pipeline_run_button）→ :422；删流水线时 pre_delete → :215。**用户点「提交」得到的是假成功——本地只跳转链接，调度平台从未接到任务**；选 dolphinscheduler/azkaban 亦然。三个文件另含大量 `# todo`（各 7 处），host 硬编码腾讯内网 `*.oa.com` | **用户裁决（2026-12-16）：走 Airflow 真实对接补实现**（三引擎中 default 即 airflow，模板参数 crontab/selfDepend/ResourceGroup/跨流依赖全为 Airflow 原生语义，语义层零自研）。设计另立：`docs/superpowers/specs/2026-12-16-etl-airflow-integration-design.md`；dolphinscheduler/azkaban 两空壳文件维持现状（对接源不可得，不再放大假成功入口，Airflow 落地验证后按同模式评估或裁撤）。否决：统一 Argo（需自研 selfDepend/跨流依赖/补数三个语义层 = 自研半个 Airflow） |
| 死配置键 | `ENABEL_ALERT_HOMEPAGE`（拼写错+0 消费）、`DATASET_SAVEPATH`、`AIHUB_NAMESPACE`、`SERVICE_PIPELINE_ZIPKIN` 等 15+ | 记档：逐键裁决（占位 vs 冗余），独立小批次 |
| vision admin.ts | 硬编码外部 IP `11.187.53.46:8080`（vision/src/api/admin.ts:3）但全 vision 无 import——死文件不进 bundle | 记档：冗余死码，非运行时死链 |

### 1.3 基线纠错（03/07 清单错误修正，避免后续翻错案）

- `MyRoleModelView` **已注册**（security.py:240 挂到 SecurityManager，FAB 4.3.7 manager.py:776-778 自动 add_view）——03 清单 L29-1「未注册」结论错误。
- 后端无 vgpu 字段（03 清单 vgpu 相关表述不成立；vgpu 只存在于 job-template 示例与监控面板）。
- 「有表无视图」大面积不成立：metadata_table/metric/dimension/repository/images/docker/nni/run/workflow 均有已注册 REST API；favorite 有通用收藏端点消费。真孤儿仅 `user_attribute` 模型（全仓库无 import）与 `kfservice`（代码已删、迁移残留）。
- Phase 1 已闭环确认：chat 多模态四方法、ChatLog（ADUGTemplate 通用页+菜单）、dataset 上传/探索、sqllab 真执行、service_pipeline config 列、wechat 凭证环境变量化。

## 2. 目标 / 非目标 / 反目标

**目标（本批六项，各自可验收闭环）**

1. `MAX_TASK_GPU` 补 config 定义并接入活的资源校验链路（view_task/view_notebook/view_nni），平台 GPU 上限真实生效。
2. 标注平台菜单指向修正（`/labelstudio/`），不再错挂库表 API。
3. AIHub「全部应用」菜单接入既有 `/model_market/all/api` 端点。
4. 三个 beat 定时任务解注释恢复调度（notebook 自动清理等）。
5. `Pipeline.priority` 三点接线：表单可写 → 持久化 → Argo Workflow CRD 下发。
6. service_pipeline L1 编排编辑闭环：菜单启用、visionPlus 编辑器接入（既有 config/template 端点契约改造）、ID 错位修复、编辑保存回环。

**非目标（本批不做）**

- service_pipeline L2 运行闭环：`build_http` 同步服务构建、`web_log` 实现、mq 消费者镜像链路（`cube_kafka.py` 仓库无源，k8s 依赖不可验证）。
- push 消息推送族实现（企微/钉钉/飞书 webhook）——独立立项。
- 死配置键/死代码清理（`user_attribute`/`kfservice` 残留/core.py superset 血统函数/admin.ts）——逐项裁决后独立小批次。
- DataDiscovery/ShowData 占位接线（无产品语义与数据源设计）。
- disable 菜单族的后端补齐（llm_ingress/chat-plugin/计费/租赁/token——Phase 3-4 范畴）。
- vision/visionPlus 构建产物（bundle）重建入库——工作树有跨会话 WIP，重建会把 WIP 编进产物（既有裁决维持）。

**反目标（哪怕技术可行也不接受）**

- 假成功/空实现/静默降级：不虚构运行时参数、不给 gateway 半成品提供新入口放大坏体验。
- 不可验证的改动。
- 修复一项引入新问题（如解注释 beat 后改变清理语义）。

## 3. 约束

- **config.py 双写**：k8s 部署用 configmap `kubeflow-dashboard-config` 覆盖镜像内 `config.py`（install/kubernetes/cube/overlays/config/config.py）——改 `myapp/config.py` 必须**同步 overlay 副本**，否则 prod 不生效。
- **bundle 不重建**：vision/visionPlus 源码改动走 dev server（`run.sh dev start --with-vision` 起 :3001/:3002）验证；产物重建延后到 WIP 落库后。
- dev 无 celery beat/worker、无 k8s：beat/Argo 相关验证到「配置结构 + 任务注册 + CRD 字段静态断言」层，运行时生效验证记档依赖环境。
- 工作树 WIP 不触碰不提交；本批改动停留工作树由用户验收。
- 单文件 ≤1000 行；`view_service_pipeline.py` 现 735 行，新增端点预计 +150 行内，若超限拆 mixin。
- 测试：unittest（`myapp/test_*.py` 纯函数/契约级）+ dev 栈集成检查（`tests/phase*` 模式）。

## 4. 逐项设计

### 4.1 MAX_TASK_GPU 补定义 + 接入活链路（小）

- **现状核实**（builder check Q3）：`check_resource_gpu`（core.py:1519）的唯一调用方 `check_resource`（core.py:1555）全仓库**零调用**——GPU 检查是死代码；活链路只调 `check_resource_memory/check_resource_cpu`（view_task.py:276/350、view_notebook.py:203、view_nni.py:721）。03 清单 L36-1 记载「GPU 资源限制未生效（check_resource_gpu 无调用点）」正是此缺口。
- **改动**：
  1. `myapp/config.py` 资源限制配置区补 `MAX_TASK_GPU = 8`（与 core.py:1524 读取默认一致）；同步 `install/kubernetes/cube/overlays/config/config.py`。
  2. 上述 4 处 memory/cpu 检查处各补一行 `item.resource_gpu = core.check_resource_gpu(item.resource_gpu, src)`——对齐既有 per-resource 调用形态；**不**改用 3 合 1 的 `check_resource`（其 math.ceil/flash 语义会连带改变 memory/cpu 行为，铁律 10）。
- **设计合理性**：用户裁决「补定义+接线」——只补键不接线即与 ENABLE_EDGE_K8S 同类的假开关（决策 7 的逻辑同样适用），接线才是 L36-1 的真修复。`check_resource_gpu` 语义与既有 memory/cpu 检查一致：非 admin 超限**自动收敛**到上限（不拒绝，仅调整），admin 不受限；默认值与读取默认一致，行为变化仅「非 admin 超 8 卡的申请被收敛」——正是 README L36-1 宣称的平台资源限制行为。
- **验证**：单测：check_resource_gpu 对非 admin 超限收敛 / 未超限透传 / admin 透传 / 带卡型 `1(V100)` 收敛后保留卡型；dev 集成：非 admin 创建超限 GPU 任务后 resource_gpu 被收敛落库。

### 4.2 标注平台菜单指向修正（微）

- **改动**：home.py:189-196 `label_platform` 条目：`menu_type` 由 `api` 改 `iframe`（对齐 chat 聊天菜单形态，home.py:657），`url` 由 `/metadata_table_modelview/api/` 改 `/labelstudio/`（Istio VirtualService 已代理该前缀到外部 LabelStudio）；`disable: True` **维持**。
- **设计合理性**：菜单语义是外部标注平台 Web 界面而非 REST 数据源——错挂库表 API 属占位错位，改 iframe+正确前缀让「部署 LabelStudio 后取消 disable 即可用」成为一步操作。维持 disable 对齐 chat-plugin 先例（10-遗留问题处理记录 §2：后端/服务缺失时启用即 404，保持置灰）。dev 本集群无 LabelStudio，无法走查渲染——验证止于菜单 API 输出断言。
- **验证**：单测断言菜单 JSON：`label_platform` 的 `menu_type == 'iframe'`、`url == '/labelstudio/'`、`disable == True`。

### 4.3 AIHub「全部应用」菜单（微）

- **改动**：home.py `model_market.children` 首位插入 `model_all` 条目（title「全部应用」，`menu_type: api`，`url: /model_market/all/api/`；插入层级=模型市场分组内、与视觉/语音/自然语言/多模态/大模型五分类**语义同级**——builder check Q5 拍板，字面「aihub children 首位」会悬在分组之上，属层级歧义）；`view_aihub.py` 的 `Aihub_Api` 补 `add_more_info` override 设 `list_ui_type='card'`（对齐其他五个分类市场，view_aihub.py:92-98 模式——现状该类无 override，会渲染成普通表格）。
- **设计合理性**：端点已在且无 filter（天然全量），其余五个分类菜单同模式运行中；这是入口一致性补齐（五个分类各自可达而全集不可达是入口缺口）。卡片 474/502 为商业占位是 AIHub 域的既有事实（L69-1），不因不加入口而改变，Phase 4 实体化时统一处置。
- **验证**：dev server 走查：菜单出现「全部应用」→ 点击渲染卡片列表（与视觉市场同构）。

### 4.4 beat 三任务解注释（小）

- **改动**：`myapp/config.py:506-532` 三块解注释（`task_delete_notebook`/`task_push_workspace_size`/`task_adjust_node_resource`，保留原 crontab 调度周期）；同步 overlay config.py。
- **设计合理性**：
  - 生效链路真实存在：prod k8s `deploy-schedule.yaml` 运行 `celery beat`，解注释即在 prod 恢复调度；任务体全部在（非空壳）。
  - `task_delete_notebook` 是 L48-20「notebook 自动清理」的调度入口（README 无下划线条目=开源宣称），fork 起点即注释（a00ac22 单 commit 快照），无「上游有意禁用」的证据，属典型雪藏。
  - 范围维持上游语义：清理仅限 `resource_gpu != '0'` 的过期 notebook、只删 pod 不删 DB 记录（03 清单 L48-20 已知缺陷）——**不趁解注释顺带扩围**（扩围改变产品行为，属独立缺口裁决）；任务内通知走 `push_message`（空函数）仍是静默——push 族独立立项，不在本批扩散。
  - dev 无 beat：验证=beat_schedule 配置结构断言 + celery 任务注册表断言 + config 加载无错。
- **验证**：单测：三个任务名出现在 `conf['beat_schedule']`；任务可从 celery 注册表解析；dev 起 flask（config import 路径执行）无异常。

### 4.5 Pipeline.priority 接线（小中）

- **改动六点**：
  1. `view_pipeline.py:583` `Pipeline_ModelView_Base.edit_columns` 追加 `'priority'`；`edit_form_extra_fields` 补 priority `SelectField`（choices=[['high','high'],['low','low']]，default 'high'）——表单层限值域。
  2. **`Pipeline_ModelView_Api` 的 `edit_columns` 覆写（view_pipeline.py:1309）同样追加 `'priority'`**（builder check Q4：vision `savePipeline` PUT 走的正是该类 route_base `/pipeline_modelview/api`，只改 Base 则 priority 仍写不进）。
  3. `myapp/vision/src/components/FlowEditor/components/EditorBody/components/Setting/index.tsx:244` Dropdown 的 `disabled` 移除（源码改动，bundle 不重建）。
  4. workflow CRD 组装（`workflow_crd_json['spec']`，:82-119）：补 `"priority": PRIORITY_MAP[pipeline.priority]`，`PRIORITY_MAP = {'high': 100, 'low': 10}` 模块级常量；值域外 KeyError 直接上抛（越界即 bug，fail-fast 不默认兜底）。
  5. **新增 NULL 回填迁移**（builder check Q4）：存量库经 8feab47444dc 加列 nullable=True 无默认——不回填则第 4 点的 KeyError 会打断**全部存量 pipeline 的 run**（违反铁律 10：修复引入新问题；NULL 是迁移历史系统性产出，不是数据 bug）。回填 `UPDATE pipeline SET priority='high' WHERE priority IS NULL`，先例：b7c4e1a9d2f3 对 service_pipeline.config 同型处理；配 sqlite 内存迁移测试（对齐 myapp/test_migration_b7c4e1a9d2f3.py 范式）。
  6. `pre_update` 补值域校验（builder check Q4）：REST PUT 走 marshmallow **不经** WTForms SelectField——「表单层限值域」只约束 FAB Web 表单；写入口统一校验 `priority in ('high','low')` 否则显式拒绝（fail-fast 在写时，而非 run 时 KeyError）。
- **设计合理性**：
  - 字段、前端控件、DB 列全部就位，唯三处断线（写不进/控件禁用/不下发）——纯接线，无新语义发明。
  - vision 保存链路实证：`savePipeline` PUT `{...changed, expand}`（vision/src/models/pipeline/index.ts:150-162）→ priority 进 PUT 体 → `edit_columns` 补齐后可持久化。Argo `spec.priority`（int）是调度队列优先级官方字段，high/low 两档映射 100/10（前端下拉仅两档，:233-236）。
  - 生效验证边界：dev 无 Argo，验证到「PUT 持久化 + CRD dict 含正确 priority」层；集群内调度行为验证记档依赖环境。
- **验证**：单测：CRD 组装函数对 high/low 分别产出 priority=100/10、越界值抛错；回填迁移测试（NULL→'high'、非空不动）；PUT 含 priority 可写 DB、非法值被 pre_update 拒绝（dev 栈集成）；vision dev server（:3001）走查下拉可选并保存。

### 4.6 service_pipeline L1 编排编辑闭环（中）

**目标**：服务流水线从「能建能存、不能编」到「菜单可达 → 列表/新建（ADUGTemplate 既有）→ visionPlus 编辑器打开正确数据 → 拖入端点节点 → 保存 → 重开数据保持」的编辑闭环。运行部署（run）不在本层（L2 记档 §4.6.4）。

**4.6.1 菜单启用**：home.py:427-434 解注释 `model_observability`（「模型可观测」，service 分组末尾），`disable: True` → `False`。title/name 维持上游命名。

**4.6.2 编排入口修复（ID 错位消除）**：`view_service_pipeline.py` `web()`（:374-387）改为对齐 etl 模式（view_etl_pipeline.py:460-461）：

```python
url = '/static/appbuilder/visonPlus/index.html?scenes=service_pipeline&&pipeline_id=%s' % service_pipeline_id
return redirect('/frontend/showOutLink?url=%s' % urllib.parse.quote(url, safe=""))
```

visionPlus 按 scenes 取 `/service_pipeline_modelview/api/...`，ID 体系对齐（不再错传给 vision 的 `/pipeline_modelview/api/`）。

**4.6.3 改造既有端点**（builder check Q1/Q2 核实修正：`/config/` 与 `/template/list/` 端点**已存在**于 view_service_pipeline.py:433-488/:490-720——原设计「新增端点」基于不完整的第一轮端点清单，撤回；缺的不是端点而是契约对齐）：

- **`/config/<service_pipeline_id>`（既有 :433-488，改造）**：
  - GET：既有返回结构（id/name/label/project/pipeline_ui_config/pipeline_jump_button/pipeline_run_button/task_jump_button/dag_json/config）保留；`pipeline_ui_config` 维持 alert_user（上游设计、对应真实模型字段，不换 describe）；`pipeline_jump_button` 既有「资源查看」`action_url` 为空悬空——替换为两个**既有端点**跳转：「监控」→ `/service_pipeline_modelview/api/web/monitoring/<id>`（Grafana 链路）、「pod」→ `/service_pipeline_modelview/api/web/pod/<id>`（k8s dashboard 链路）；`pipeline_run_button` 维持既有空列表（运行链路是 L2，不在新界面放大半成品）。
  - POST：维持**整体覆盖**语义——visionPlus `savePipeline` 发送全量 dag_json/config（已实证 visionPlus/src/models/pipeline/index.ts:133-191，编辑器重建完整节点表后提交），etl 的节点合并逻辑（view_etl_pipeline.py:297-320）为部分态编辑器设计，不适用、不引入；**补** creator/admin 权限校验（对齐 etl :285-290；现状任何登录用户可 POST 任意 service_pipeline 的 config/dag_json，属缺陷）；**补** `core.validate_json`（config 与 dag_json 均校验，坏 JSON 显式拒绝）。
- **`/template/list/`（既有 :490-720，改造）+ 补 `/template/list/<service_pipeline_id>` 参数化路由**（visionPlus 实际调用带 id 形态，visionPlus/src/api/index.ts:4-6；内容与无参路由一致，id 不改变目录内容）：
  - **分组 key 重命名**：`__('入口')` → `'endpoint'`（`template_group_order` 同步）——visionPlus 把分组 key **原样**写进节点 `template-group`（ModuleTree/index.tsx:110），而 run 与 `get_root_node_name` 消费字面 `'endpoint'`（view_service_pipeline.py:363/367、model_service_pipeline.py:120）：不重命名则编辑闭环产出永远匹配不上 run（静默失配，验收核心断言失效）。代价：编辑器侧栏分组标题显示英文 `endpoint`（visionPlus 直接以 key 为标题）——run 契约强制的取舍，中文语义走模板 label/describe。
  - **模板重命名**：kafka 模板 `template_name` `__('kafka')` → `'mq'`（run 检查 `root_node['template']=='mq'`）；**参数契约保留**（topic/consumer_num/bootstrap_servers/group，:503-554）——这是 `mq-pipeline/cube_kafka.py` 在仓库内存世的唯一真实参数契约，原设计「清空参数（契约无源）」前提被证伪，撤回；label 维持中文可读名。
  - **新增 gateway 模板**（run 检查 `template=='gateway'` → `build_http` 为 pass）：templte_ui_config 空，describe 明示「同步网关构建未实现（L2）」。
  - **逻辑节点/功能节点两组维持原样**（switch/http/自定义方法——处理节点，经 configmap 由运行时镜像消费，分组 key 无 run 依赖）。

**4.6.4 L2 边界记档（本批不做）**：`build_http`（同步服务）与 `web_log` 的实现、mq 消费者镜像（`cube_kafka.py`）链路、处理节点模板族——依赖 k8s 与外置镜像契约。届时 `/config/` 的 `pipeline_run_button` 再接入。

**设计合理性**：
- visionPlus 的 scenes 机制完全通用（`/{scenes}_modelview/api/*`，visionPlus/src/api/index.ts:4-16），前端零改动即可承载（需 dev 走查确认无 scenes 特定分支；若有，最小源码改动，bundle 不重建）。
- 节点数据结构天然兼容：visionPlus 保存的节点 dict（label/location/template/template-group/task-config/upstream，visionPlus/src/models/pipeline/index.ts:157-168）与 service_pipeline 的 dag_json 节点（template-group/template/upstream）同构，run 只读 template-group/template。
- 编辑闭环产出即 run 输入：模板目录按 §4.6.3 重命名后，编辑器产出的根节点（`template-group='endpoint'`、`template='mq'`）与 `get_root_node_name()`/run 的消费字面值**精确匹配** → mq 路径可走既有 build_mq_consumer（k8s 环境内真实部署），kafka 四参数随节点 task-config 进 dag_json → configmap → 运行时镜像消费。链路闭环且每一层都有仓库内存世契约支撑。
- 菜单注释块与 disable 同存（上游双重雪藏）；恢复后先解注释再 enable，路由本体（`/service_pipeline_modelview/api/`）已注册无 404 风险。

**4.6.5 验证**：
- 单测（对齐 myapp/test_*.py 范式）：config GET 契约（结构/不存在分支/jump_button 指向真实端点）；POST 权限（非 creator 非 admin 拒绝）、坏 JSON 拒绝、落库；template/list（分组 key 精确为 `'endpoint'`、含 mq/gateway 模板、kafka 四参数保留、template_group_order 同步）、`/template/list/<id>` 与无参路由同内容；web redirect 目标 URL 断言。
- dev 栈集成（后端 :8080 + visionPlus dev server :3002）：菜单 API 含 model_observability 非 disable → ADUGTemplate 列表页 → 新建（表单）→ web 入口 302 到 showOutLink → visionPlus scenes=service_pipeline 加载 config → 拖入 mq 端点节点（参数表单呈现 kafka 四参数）→ 保存 POST → DB dag_json 断言根节点 `template-group='endpoint'`/`template='mq'` → 重开页面节点/位置保持。

## 5. 验证方案汇总

| 项 | 单元测试 | dev 集成验证 |
|---|---|---|
| 4.1 MAX_TASK_GPU | check_resource_gpu 收敛/透传/卡型保留 | flask 启动无异常；非 admin 超限任务收敛落库 |
| 4.2 标注平台 | 菜单 JSON 三字段断言 | 菜单 API 输出 |
| 4.3 全部应用 | — | dev server 走查菜单+卡片列表 |
| 4.4 beat | beat_schedule 三键 + celery 任务注册 | flask 启动无异常 |
| 4.5 priority | CRD 映射/越界抛错 + NULL 回填迁移 + PUT 值域校验 | PUT 持久化 + CRD 断言 + vision(:3001) 走查 |
| 4.6 service_pipeline | config/template/web 契约（§4.6.5） | 后端+visionPlus(:3002) 全链路走查（§4.6.5） |

失败即失败，全部如实记录；不改用例凑通过率。

## 6. 风险与对策

| 风险 | 对策 |
|---|---|
| config.py 双写遗漏（overlay 未同步） | 设计约束 §3 明示；overlay 同步靠 diff 自查 + 交付说明列出双写文件清单 |
| kafka 参数契约在 visionPlus 渲染兼容性 | 既有四参数形态与 etl 模板参数同构，风险低；dev 走查先行 |
| visionPlus 存在 scenes 特定分支 | 走查发现后评估最小前端源码改动（bundle 不重建，WIP 约束） |
| beat/priority/Argo 运行时行为 dev 不可验 | 验证边界如实记档（配置/CRD 静态断言层），不声称运行时生效 |
| view_service_pipeline.py 行数超限 | 现 735 行，新增约 +150；超 1000 则拆 `service_pipeline_editor_mixin.py`（参考 chat_media_mixin 模式） |
| gateway 端点模板误导用户以为可运行 | 模板 describe 明示「同步网关构建未实现（L2）」；编辑器不提供运行按钮（§4.6.3） |

## 7. 决策记录

1. **批次范围**（用户裁决 2026-12-16）：微项包 + service_pipeline L1；L2 运行链路与 push 族不进本批（L2 不可验证、push 属功能开发）。
2. **记档方式**（用户裁决）：雪藏分析并入本设计文档 §1，不单写 11-雪藏功能清单.md。
3. **beat 范围**：解注释恢复调度但清理语义维持上游（GPU-only/不删 DB 行）——扩围属 L48-20 独立缺口，不趁修夹带（铁律 10）。
4. **priority 映射**：high/low → 100/10（Argo int 语义，前端两档）；越界 KeyError 上抛不兜底（铁律 11）。
5. **service_pipeline 编辑器运行按钮**：L1 不提供（运行链路半成品，不在新界面放大）；列表页既有「部署」链接维持原状。
6. **标注平台菜单**：iframe + `/labelstudio/` + 维持 disable（对齐 chat-plugin 先例：服务缺失不启用）。
7. **ENABLE_EDGE_K8S 不补定义**：边缘集群本体不存在（L31-1），补开关即造假开关；与 MAX_TASK_GPU 区别对待（后者接线后消费链真实生效）。
8. **模型可观测菜单**：恢复上游原命名与位置（service 分组末尾），不做产品改名（裁决类最小改动）。

**Builder check 修正与追加裁决（2026-12-16，全部经当前工作树核实）**

9. **§4.6.3 事实纠错（Q1）**：`/config/`（:433-488）与 `/template/list/`（:490-720）端点已存在——「新增端点」改为「改造既有端点」；「visionPlus 无对应端点」「mq 镜像参数契约仓库无源」两条主张撤回（kafka 四参数即契约，保留）；既有逻辑/功能节点模板组保留，不做整体替换。
10. **模板目录对齐 run 契约（Q2）**：分组 key `入口`→`endpoint`、模板名 `kafka`→`mq`——visionPlus 原样写分组 key 进节点而 run 消费字面值，不对齐则编辑闭环静默失配；侧栏显示英文 `endpoint` 是 run 契约强制的取舍。新增 gateway 模板（describe 注明 L2 未实现）。
11. **MAX_TASK_GPU（Q3，用户裁决）**：补定义+接入活链路（`check_resource` 死链不采用 3 合 1 接法，只在 4 个调用点补 GPU 行，避免连带改变 memory/cpu 语义）；否决「只补键」（假开关）与「撤项」（L36-1 有明文缺口记载）。
12. **priority 存量回填（Q4）**：新增回填迁移（NULL→'high'，先例 b7c4e1a9d2f3）——不回填则 CRD KeyError 打断全部存量 pipeline run（铁律 10）；`edit_columns` 两处同步（Base:583 + Api:1309 覆写，vision PUT 走后者）；`pre_update` 值域校验（PUT 走 marshmallow 不经 WTForms）。
13. **「全部应用」菜单层级（Q5）**：插 `model_market.children` 首位（与五分类语义同级），非 aihub 顶层。
14. **config POST 语义**：维持整体覆盖（visionPlus 发全量态，已实证）+ 补 creator/admin 权限校验与 JSON 校验（现状无校验属缺陷，权限模型对齐 etl 先例）。
15. **pipeline_jump_button**：既有「资源查看」action_url 空悬空——替换为 monitoring/pod 两个既有真实端点，不虚构外部链接。
