# 商业版与仓库外功能补齐设计（2027-01-01）

> **用户指令（2027-01-01，原话）**：「仓库外和商业版功能都要实现」。
> 本设计覆盖 `docs/功能核查/03-缺口清单.md` B 栏（商业版或仓库外功能 88 条）中未实现/部分实现项、A 栏原「占位裁决」项
> （计费租赁族、多租户、数据血缘、边缘集群、国产卡、8 国语言、多 python/cuda 基础镜像）、`07-功能全集重组清单.md` §11 的商业版 DOC 项，
> 以及 `10-遗留问题处理记录.md` §3 剩余建议中的 chat-plugin。
> **本设计推翻此前「占位不翻案」裁决**（用户为最终裁决人）；环境受限项仍按「交付可执行代码 + 不伪造联调」执行。
> 规格来源：官方文档快照 `../cube-studio-docs/docs/`（fetch_date 2026-12-16）。文档行号与本仓库已漂移，实现以仓库现状为准。

## 1. 验收口径

1. **平台侧能力必须真实可用**：数据模型 + alembic 迁移 + REST 接口 + 菜单/页面 + 单测，缺一不算实现。
2. **依赖外部环境**（硬件、第三方服务、镜像仓库、模型权重）的部分：交付可执行的构建/部署/对接代码 + 静态守卫或 mock 单测；不伪造联调结果，文档标注「待环境」。
3. **仓库外本体不复制进仓库**：LabelStudio 本体、Prometheus/Grafana、vLLM 引擎、400+ 预训练模型权重与各模型 `app.py`——平台侧对接能力实现到位，边界逐条写明（§4）。
4. 每条目完成后在 `03-缺口清单.md` / `07-功能全集重组清单.md` 行级刷新结论与证据（commit）。

## 2. 全局约束

- 工程铁律（`CLAUDE.md`）：解决根因；禁止 catch-and-swallow / 静默降级 / 吞异常；系统错误快速失败上抛，业务降级才允许 fallback；测试失败先查根因；单文件 ≤1000 行；新逻辑外置新模块，原始文件只留最小接线。
- **成熟开源软件优先（用户指令 2027-01-01：「所有的功能要分析成熟开源软件，避免重复造轮子」）**：每个子功能先做选型分析（候选、许可证、契合度），有成熟 OSS 覆盖的必须集成（适配层/客户端 + 部署清单 + mock 单测），不自研同类引擎；只有平台特有的胶水（权限、菜单、与既有模型/接口对接）才自研，并在报告中写明「无现成轮子」的理由。选型结论见 §7。
- 既有大文件只允许最小接线：`view_inferenceserving.py`(1396)、`view_chat.py`(1720)、`baseApi.py`(2393)、`config.py`(1005)、`home.py`(861)、`schedules.py`、`security.py`。新功能一律新模块 + mixin/函数调用接入。
- **共享文件所有权**：实现阶段子代理只创建新文件；`myapp/views/__init__.py`、`home.py`、`config.py`、`security.py`、`tasks/schedules.py`、`frontend/src/routerConfig.tsx`、`init/*.json`、`migrations/versions/*` 的链式接线由集成者统一执行。子代理在报告中给出「接线清单」。
- **迁移**：每个工作包一个迁移文件（revision 已分配，`down_revision` 暂指当前 head `f8a9b0c1d2e3`，集成时串成单链）；用 `sa.inspect` 做存在性判断保持幂等；配 `myapp/tests/migrations/test_migration_<rev>.py`（mock `op`）。
- **测试**：`bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/<域>/test_<x>.py'`；需要新表时在 `setUpClass` 用 `db.metadata.create_all(bind=db.engine, tables=[...])`（dev 库，幂等），禁止跑 `myapp db upgrade` / `flask init`。
- **前端**：`menu_type='api'` 菜单由 ADUGTemplate 通用渲染，免重建；`innerRoute` 菜单必须新增 `src/pages/<X>/` 并在 `routerConfig.tsx` 注册同名 key（`test_home_menu.py` 守卫），bundle 在集成阶段统一重建一次（`cd myapp/frontend && npm run build`，注意 distChat 备份）。
- **种子**：`init-job-template.json` / `init-aihub.json` 改动以补丁文件交付（`docs/superpowers/plans/patches/2027-01-01-<wp>.json`，与原文件同构的子集），集成时合并（已合并入种子 JSON，临时补丁文件 2027-01-01 清理，历史见 git）；算子升级须 `force_update: true`、去「商业版/enterprise」标记。
- 工作树既有 WIP 不触碰：`MEMORY.md`、`__issue.md`、`.__issue.md`、`celerybeat-schedule.db`。

## 3. 工作包总表

| WP | 名称 | 覆盖条目 | 关键规格文档 |
|---|---|---|---|
| ~~A~~ | ~~大模型网关（服务网关 / Token 中转）~~ **用户裁决（2027-01-01）：不实现** | ~~L78-8、L78-9、L63-2(sidecar 插件语义)~~ | — |
| B1 | 计量计费 / 账单 / 发票 / 充值 / 配额 6 场景 | L36-2、L36-3、L36-6、L36-7、DOC-5、DOC-11、DOC-29 | `03-平台使用/10-计量计费/计量计费.md`、`06-二次开发/数据库结构/02-项目计费与账户.md` |
| B2 | 算力租赁 / 存储租赁 / 算力市场 | L34-1、L35-1、L35-2、DOC-6 | `03-平台使用/02-资源与存储/机器租赁.md` |
| C | 多租户隔离 | L29-4 | `04-运维管理/多租户隔离.md` |
| D | 数据血缘 / 数据大屏 / 可视化模型定义 / 平台监控页 | DOC-15、DOC-23、DOC-27、L65-1~5、L65-8 | `06-二次开发/API参考/通用血缘链路接口.md`、`04-运维管理/数据大屏.md`、`03-平台使用/06-任务流与训练/可视化模型定义.md`、`01-架构原理/监控体系/` |
| E | AIHub：SDK / 运行时 / 一键转 / 算子 / 自动学习 | L57-1、L66-1、L67-1、L69-1、L70-1、L71-1、L72-1、L73-1、L74-1、L75-1、L75-2、L77-1、L83-1 | `03-平台使用/09-数据智能与市场/AIHub模型市场.md`、`06-二次开发/AIHub算法应用开发.md`、`03-平台使用/03-在线开发/SDK使用.md` |
| F | 商业版悬空算子（5 个子包） | L33-2、L46-1~3、L50-1、L52-1、L76-1、L79-1、L80-1 | `05-任务模板/*`、`07-参考速查/任务模板注册速查.md` |
| G | 镜像族（ml-server / 多环境 notebook / python-cuda 矩阵 / ARM） | L33-1、L47-2、L48-9、L63-8、L68-1、DOC-10 | `06-二次开发/镜像构建/*`、`02-部署安装/GPU与异构算力/ARM64部署与多架构镜像.md` |
| H | 推理服务增强（sidecar 装配 / JWT / 分流 / 指标 / TensorBoard / 镜像保存） | L48-11、L48-12、L49-7、L62-1、L63-1、L63-2、L63-11、DOC-25 | `06-二次开发/推理服务JWT认证.md`、`03-平台使用/07-服务化与推理/*` |
| I | 国产算力 / 边缘集群 / Serverless / 国产元数据库 / 存储类型 | L31-1、L33-2、L38-2、L40-1、L48-17、L48-18、L78-7、DOC-2、DOC-4 | `02-部署安装/GPU与异构算力/*`、`02-部署安装/部署方式/边缘集群部署-KubeEdge/*` |
| J2 | ETL 内置数据分析引擎（47 算子） | DOC-13 | `06-二次开发/数据ETL调度引擎对接.md`、`06-二次开发/镜像构建/数据分析运行镜像与算子开发.md` |
| J3 | IM 机器人 / 8 国语言 / Agent 配置 / 任务推荐 | L41-1、L45-5、DOC-20、DOC-34、10 §3-2 | `06-二次开发/API参考/特殊接口详情/06-智能体与对话.md` |
| K | 标注平台平台侧管理 | L45-1~4、L45-9、L74-1 | `03-平台使用/08-数据标注/标注平台/*`、`06-二次开发/LabelStudio标注开发.md` |

## 4. 边界声明（无法在本仓库「实现」的部分）

| 条目 | 边界 | 平台侧交付 |
|---|---|---|
| L45-1~4 / L45-9 标注能力本体 | LabelStudio 本体在独立仓库（`../label-studio`） | WP-K：项目/成员/任务分配/审核/质量/状态/webhook 的平台侧管理与 LS API 对接 |
| L65-1~5 / L65-8 监控本体 | Prometheus/Grafana/DCGM/node-exporter 在集群 | WP-D：平台侧监控页（经 Prometheus 查询）+ npu/vGPU 看板与 exporter 清单 |
| L69-1 / L77-1 400+ 预训练模型 | 模型权重与各模型 `app.py` 不在仓库，无法凭空生成 | WP-E：SDK + 应用运行时 + 一键转 + 部署链路 + 参考应用 `app1`；卡片仅对仓内真实应用开放操作 |
| L78-1 vLLM 推理引擎 | 引擎在外部镜像 | 已有接入链路（deploy-service→InferenceService），不复制引擎 |
| L33-1 ARM / L33-2 国产卡 / L48-17~18 | 硬件与驱动不在仓库 | WP-G/I：多架构构建脚本、资源名映射、镜像配方、部署清单；真实运行待环境 |

## 5. 各工作包契约

### 5.0 计费基础（集成者先行，WP-B1/B2 共用）

- `myapp/models/model_pod.py`：`Pod`（表 `pod`）：`id, name, cluster, namespace, project_id(FK project), user_id(FK ab_user), labels, annotations, node_selector, status, org, pod_type, host, resource(JSON 文本：cpu/memory/gpu), start_time, end_time, changed_on, expand`；`price` 属性 = `conf['PRICE_FUN'](pod)` 每小时单价 × 时长（秒）/3600，保留 2 位；`PRICE_FUN` 缺失或异常 → 0（文档既有语义）；`duration_hours` 属性。
- `myapp/models/model_bill.py`：`Bill`（表 `bill`）：`id, user_id(FK ab_user), bill_id, status, date, amount, discount_amount, voucher, balance_payment, details, expand`；`bill_type` 放 `expand.bill_type`（`day_bill` / `recharge` / `rental` / `storage_lease`）。
- `MyUser.get_balance() -> float` / `add_balance(amount)` / `deduct_balance(amount)`（`security.py`，`balance` 为 JSON 文本；加锁读改写）。
- 迁移 `a0b1c2d3e4f5`（down `f8a9b0c1d2e3`）。

### 5.1 WP-A 大模型网关（**用户 2027-01-01 裁决：不实现**）

用户指令：「大模型网关不实现」。本工作包取消：不建 `ingress`/`llm_key`/`token_model` 模型与 `/llm/api` 路由，不启用「服务网关」与 TOKEN 租赁三菜单，不交付网关引擎与 sidecar 网关镜像。L78-8 / L78-9 与 L63-2 的网关插件族维持未实现（裁决在案，后续不翻案）；推理服务 JWT 认证（L63-11）独立成文，仍按 WP-H 实现。

### 5.2 WP-B1 计量计费 / 账单 / 发票 / 充值 / 配额

- 模型 `myapp/models/model_invoice.py`：`Invoice`（`invoice`：`apply_date, content, header, amount, method, property, status, rejection, expand` + 审计）。
- 工具 `myapp/utils/billing/`：`pricing.py`（PRICE_FUN 包装）、`metering.py`（pod 用量聚合）、`day_bill.py`（日结，幂等：同 user+date 只生成一条）、`recharge.py`（订单号 `RC`+时间戳+6 位随机、`settle_order` 幂等入账、渠道 wechat/alipay/offline）、`quota_scenes.py`（6 场景配额 + 历史任务总和）。
- 采集 `myapp/tools/watch_pod.py`（监听集群 pod 生命周期 upsert `pod` 表；supervisord 拉起）。
- 视图：`view_pod.py`（`/pod_modelview/api` 只读）、`view_bill.py`（`/bill_modelview/api` + `/detail/<bill_id>` + 支付 action）、`view_invoice.py`（`/invoice_modelview/api`）、`view_recharge.py`（`/recharge_modelview/api`：`/account`、`/order/create`、`/order/status/<id>`、`/order/confirm/<id>`、`/notify/<channel>`）。
- 定时：`myapp/tasks/billing.py` 的 `task.day_bill`（每天 03:10）。
- 配额：`Quota` 增历史总和字段（`max_history_cpu/mem/gpu`）；`quota_scenes.py` 提供 `check_scene_quota(scene, ...)`，`scene ∈ {notebook, docker, pipeline, nni, service, inference}`；接线由集成者完成。
- 页面：`pages/Recharge`（key `recharge`）。菜单启用：计量计费、账单支付、充值、发票。
- 迁移 `b1c2d3e4f5a6`。

### 5.3 WP-B2 算力租赁 / 存储租赁 / 算力市场

- 模型：`model_rental_instance.py`（`rental_instance`：`rental_type(single_gpu|whole_machine), charge_mode(on_demand|daily), price_per_hour, price_text, auto_renew, image_category(ide|dev|model_market|inference|custom), image_config, resource_cpu/memory/gpu, status, pod_name, namespace, host, url, ssh_host, ssh_port, ssh_user, ssh_password, storage_lease_id, start_time, stop_time, release_time, expand` + 审计）、`model_storage_lease.py`（`storage_lease`：`name, user_id, cluster, is_workspace, size, mount_path, pvc_name, status, expand` + 审计）。
- 工具 `myapp/utils/rental/`：`instance.py`（独立 Pod 生命周期：创建/开机/关机/释放、泛域名入口、SSH 信息）、`market.py`（空闲机器与单价）、`billing.py`（按量 = 时长 × 单价；按天读 `Bill`；余额扣减）、`storage.py`（PVC `storagelease-{id}`、扩容、释放、事件分段账单）。
- 视图：`view_rental.py`（`/rental_instance_modelview/api` + `market` + 生命周期 action）、`view_storage_lease.py`（`/storage_lease_modelview/api` + 扩容/释放专用端点）。
- 定时：`myapp/tasks/rental.py`（自动续费、欠费释放）。
- 配置：`ENABLE_RENTAL=False`、`RENTAL_WORKSPACE_FREE_GB=20`、`RENTAL_DATADISK_PRICE_PER_GB_HOUR=0`、`RENTAL_STORAGE_MAX=10000`、`RENTAL_NAMESPACE='rental'`、`RENTAL_PRICES`（按 gpu-type 的每小时单价）。
- 页面：`pages/ComputeLeasing`（key `compute_leasing`）、`pages/StorageLease`（key `storage_lease`）。菜单启用：算力市场、存储资源、实例管理。
- 迁移 `b2c3d4e5f6a7`。

### 5.4 WP-C 多租户隔离（集成者）

- 租户 = `MyUser.org`；`ENABLE_MULTI_TENANT=False` 默认关；`MyUser.is_system()`（`username=='admin'` 或 `org=='system'` 或 org 空）；开启后非系统用户 `org` 表单只读。
- `myapp/utils/tenant.py`：`tenant_scope(query, user_column)` / `TenantFilter` mixin；三级可见范围：系统管理员全部、租户管理员同 org、普通用户自己（叠加既有项目组权限）。
- 覆盖视图：项目组、机器/节点、存储、Notebook、任务流/任务、推理/内部服务、模型、数据集/维表/库表、镜像、消息、账单、整体资源。
- 与资源组 `org`（`Project.expand.org` / `Task.org` / `Notebook.org`）同名不同义：租户只读 `MyUser.org`，不改调度语义。

### 5.5 WP-D 血缘 / 大屏 / 模型定义 / 监控页

- `myapp/utils/blood.py`（从库内实体实时构建血缘图：库表/指标/维表 ↔ 数据集 ↔ SQLLab 查询 ↔ ETL 任务流 ↔ 训练任务流/任务 ↔ 模型 ↔ 推理服务）、`myapp/views/view_blood.py`（`/blood`：`/search/node`、`/search/name`、`/show/<node_id>`，GET，响应结构按文档 B 节；`BLOOD_JSON_PATH` 可覆盖为静态 JSON）。
- `myapp/views/view_dashboard.py`（`/dashboard/api/layout`、`/dashboard/api/widget/<id>`）、`myapp/utils/py/py_dashboard.py`（`build_scope` 按 `g.user` 行级裁剪）。
- `myapp/models/model_model_define.py`（`model_define`：`name(唯一英文名), describe, project_id, workflow(8 引擎), dag_json, config, expand`）、`myapp/views/view_model_define.py`（`/model_define_modelview/api` + `/config/<id>`、`/template/list/`、`/submit_model_define/<id>`、`/web/<id>`）。
- `myapp/views/view_monitor.py`（`/monitor/api`：机器 GPU/CPU/内存/网络/磁盘/IB/NPU、Pod、推理服务指标，经 `py_prometheus` 查询；Prometheus 不可达显式上抛）+ `install/kubernetes/prometheus/grafana/dashboard/npu.json` + vGPU exporter 清单。
- 页面：`pages/Blood`（key `blood_relation`）、`pages/Dashboard`（key `dashboard`）、`pages/ModelDefine`（key `model_define`，画布编排）、`pages/Monitor`（key `monitor`）。
- 迁移 `d1e2f3a4b5c6`。

### 5.6 WP-E AIHub

- SDK `aihub/src/cubestudio/`：`request/model.py`、`request/model_client.py`（`Client(Model)` 通用 CRUD + `init(host, username, token)`）、`dataset/dataset.py`（compress/decompress/encrypt/decrypt/upload/download）、`train/task.py`（Project/Job_Template/Pipeline/Task/Notebook/InferenceService）、`aihub/model.py`（`Model` 基类 + `Field`/`Validator`/`Field_type`）、`aihub/web/server.py`（同步推理 `/aihub/<name>/api/model/<name>/version/<ver>/`、异步 `/aihub/<name>/api/async/`、Gradio 挂载 `/gradio/aihub/<name>/`）、`aihub/web/celery_app.py`、`docker/entrypoint.sh`、`setup.py`。
- 参考应用 `aihub/deep-learning/app1/`（`app.py`/`Dockerfile`/`init.sh`/`README.md`/`example.jpg`）。
- 算子 `job-template/job/aihub/`：`launcher.py`（register）、`client.py`（inference）、`Dockerfile`、`build.sh`、`README.md`、`tests/`。
- 平台侧：`myapp/utils/aihub_actions.py`（一键转 notebook / 一键微调转 pipeline / 部署 web / 卸载）、`myapp/utils/aihub_deploy.py`（K8s Deployment/Service/VirtualService）、`myapp/utils/automl.py` + `myapp/views/view_automl.py`（`/automl_modelview/api`）+ `myapp/models/model_automl.py`（`automl` 表）、`myapp/utils/chat_aihub.py`（对话 aihub 接口模式真实调用）。
- 视图 `view_aihub.py` 增：`notebook/<id>`、`train/<id>`、`service/<id>`、`service/delete/<id>`、`web/<id>`；卡片 `utils/aihub_card.py` 渲染真实操作链接（去 `javascript:void(0)`）。
- 边界：474 张 `price=1` 卡片无应用代码，保持不可操作；仅仓内真实应用可一键操作。
- 迁移 `e1f2a3b4c5d6`。

### 5.7 WP-F 商业版悬空算子（子包划分）

每个算子目录交付 `Dockerfile` + `build.sh` + `README.md` + 入口脚本 + `tests/`；种子补丁 `docs/superpowers/plans/patches/2027-01-01-<子包>.json`（已合并入种子 JSON，临时补丁文件 2027-01-01 清理，历史见 git；含 `force_update: true`、`gitpath` 指向真实目录、args 按入口 argparse 全集、describe 去「商业版」、expand 去 `enterprise`、image tag 与 build.sh 一致）。

| 子包 | 目录 |
|---|---|
| F1a 分布式框架 | mindspore、deep-learning-framework(mindformers)、megatron、deepspeed、colossalai、mpi、megatron-lm、fairscale、parallel-formers、alpa、hivemind、oneflow、baichuan2 |
| F1b 大模型工程 | llama-factory、llama_factory、llama3、opencompass、llm-evaluation、llm-safety-eval、llm-benchmark、llm-quantization、llm-prune、llm-distillation、model-quantization、model-distillation、chatgpt、aigc |
| F2a CV/语音/NLP | yolo26、paddleocr-train、vit-train、swinb-train、structbert-train、voice-process(3 模板)、paddlespeech-train |
| F2b 传统 ML/特征 | crf、fm、hmm、mcmc、mem、svd、svm、apriori、mst、clustering、feature、model_compression |
| F2c 推荐模型 | din、comirec、mind、mmoe、ple、esmm、dtower、deepfm、youtube |

无文档规格的算子按算法通行定义实现（真实可训练/推理的代码 + 极小样例数据冒烟测试），不写空壳。

### 5.8 WP-G 镜像族

- `images/serving/ml/`（ml-server：sklearn / xgboost / PMML，`python server.py --config_path /config/config.json`，端口 80）+ 接入 `INFERNENCE_IMAGES['ml-server']`。
- `images/jupyter-notebook/`：R、Julia、python2.7/3.6/3.7/3.8/3.9/3.10、CubeStudio 专有环境多内核镜像配方 + `build-matrix.sh`；`images/ubuntu-gpu/build-matrix.sh`（python × cuda 基础镜像矩阵）。
- ARM：`images/sources.list-ubuntu20.04.arm64`、`install/kubernetes/gpu/Dockerfile-arm64`、前后端/notebook/nni/theia 的 buildx 多架构构建脚本。
- `dev/common/build.sh`（品牌化一键构建）。
- `images/README.md` 镜像目录（构建方法 + tag）；静态守卫单测 `myapp/tests/admin/test_image_recipes.py`。

### 5.9 WP-H 推理服务增强

- `myapp/utils/inference_sidecar.py`（JWT RSA 密钥生成；istio `RequestAuthentication` + `AuthorizationPolicy` 下发与清理；sidecar 容器装配入口，仅装配非网关类 sidecar）、`myapp/views/inference_sidecar_mixin.py`。
- 网关插件类 sidecar（rate_limit/jwt 之外的限速/黑白名单/额度/提示词模板/参数映射/固化/脱敏/重试/联网/内容安全）随 WP-A 取消，不再实现。
- `myapp/utils/inference_traffic.py`（随机分流 / header 分流 / 流量复制 / 服务优先级 / GPU 弹性伸缩）、`myapp/utils/inference_metrics.py`（模型指标可视化）、`myapp/utils/tensorboard.py` + 端点、`myapp/utils/notebook_image.py`（环境镜像保存）、Open-WebUI sidecar 选项。
- L49-7 逐项核对补缺（Workflow 暂停恢复、定时调度最大保留实例数等）。

### 5.10 WP-I 国产算力 / 边缘 / Serverless / 国产库 / 存储类型（集成者）

- `GPU_RESOURCE_MAP` 扩 14 项（gpu/mig/npu310/npu310p/npu910/vnpu/dcu/vdcu/vdcu1/mlu370/mx/xpu/mthread/gcu）+ `GPU_NONE` 注入 + `VGPU_DRIVE_TYPE` 消费；MIG/vNPU/vDCU 虚拟化配置面。
- 边缘集群：`ENABLE_EDGE_K8S` 定义、notebook 代理 IP 分支、集群类型字段（standard/edge/serverless）、节点标签白名单补 `node-role.kubernetes.io/edge`（空值）等、KubeEdge 部署清单。
- Serverless：`ENABLE_ALIYUN_SERVERLESS` / `ENABLE_TKE_SERVERLESS` + 集群类型 serverless 的调度适配（污点容忍 / 注解）。
- 国产元数据库（OceanBase/人大金仓/达梦）：方言分支配置面 + mock 单测。
- 存储盘类型：NFS/CFS/OSS/NAS/COS/GlusterFS/CephFS/S3-MinIO 的卷挂载支持。

### 5.11 WP-J2 ETL 内置数据分析引擎

- `myapp/views/view_etl_pipeline_data_analysis.py`（`DATA_ANALYSIS_ETL_PIPELINE`：`all_template`（`templte_list` 47 算子）、`pipeline_config_ui`、`pipeline_jump_button`、`pipeline_run_button`、`submit_pipeline`、`delete_pipeline`）、`myapp/utils/k8s_data_analysis.py`（ConfigMap + Job 提交）。
- `images/data-analysis/`：runner + `app/operators/`（`OPERATOR_REGISTRY`，签名 `(ctx, upstream, **params)`，分组 ingest/row_ops/col_ops/agg_join/window_ops/feature/ml/control/platform/custom/result）+ 单测。

### 5.12 WP-J3 IM 机器人 / 多语言 / Agent 配置 / 任务推荐

- `myapp/views/view_chat_dingtalk.py`（`/dingtalk/chatgpt/<chat_name>`，HMAC-SHA256 验签）、`view_chat_wework.py`（`/wework/chatgpt/<chat_name>`，WXBizMsgCrypt）、`view_chat_wechat.py`（`/wechat/token`、`/wechat/jsapi`、`/wechat/chatgpt/<chat_name>`）、`myapp/utils/im_crypto.py`。
- 多语言：前端 `src/locales/main.{ja,ko,fr,de,es,ru}.ts` + 语言切换；后端 `myapp/translations/<lang>/LC_MESSAGES/messages.po`；`LANGUAGES` 配置扩 8 语言。
- Agent 配置：`myapp/models/model_chat_plugin.py`、`myapp/views/view_chat_plugin.py`（`/chat_plugin_modelview/api`）、`myapp/utils/chat_agent.py`（工具调用循环）。
- 任务推荐：`myapp/utils/job_template_recommend.py`（基于现有 pipeline 共现频率的上下游推荐）+ 端点。

### 5.13 WP-K 标注平台平台侧管理

- `myapp/utils/label_studio_client.py`（LS API 客户端：项目/任务/成员/webhook/存储/导出）、`myapp/models/model_label_studio.py`（`label_assignment`、`label_review`、`label_quality`）、`myapp/views/view_labelstudio.py`（`/labelstudio_modelview/api`：项目 CRUD 代理、成员角色、任务分配、审核、质量打分、状态、webhook 接收 `/webhook`）。
- 与既有 `label_studio_proxy.py`（ML backend）并存；LS 不可达显式上抛。
- 迁移 `c1d2e3f4a5b6`。

## 7. 成熟开源软件选型（用户约束：分析成熟开源软件，避免重复造轮子）

> 每个工作包在最终报告中给出「开源选型」表（子功能 | 候选 OSS（许可证） | 选定 | 集成方式 | 环境受限说明）。下表为立项初判，实现时以核实后的官方文档为准。

| WP | 子功能 | 候选 OSS（许可证） | 初判 |
|---|---|---|---|
| B1 | 计量/成本分摊 | OpenCost（Apache-2.0） | 集成；不自研采集与计价引擎 |
| B1 | 账单/发票/预付余额 | Lago（AGPL-3.0）、Kill Bill（Apache-2.0） | 集成其一；本地只留支付订单与幂等 glue |
| B1 | 支付渠道 | wechatpayv3、alipay-sdk-python | 用官方 SDK |
| B2 | 存储租赁后端 | k8s StorageClass + CSI 驱动 | 集成；不写 in-tree 卷插件 |
| D | 数据血缘 | OpenLineage + Marquez（Apache-2.0）、DataHub（Apache-2.0） | 集成其一；`/blood` 为适配层 |
| D | 数据大屏 | Grafana（AGPL，已部署）、Apache Superset（Apache-2.0） | 集成其一；不自研布局/图表引擎 |
| D | 模型定义画布 | React Flow（MIT）/ AntV X6（MIT）+ Keras / ONNX | 集成；不自研图编辑器 |
| D | 监控 | Prometheus / node-exporter / DCGM / npu-exporter | 已有，续用 |
| E | AutoML | AutoGluon（Apache-2.0）、FLAML（MIT） | 集成其一 |
| E | 应用运行时 | FastAPI + Gradio + Celery | 已在用，续用 |
| E | 预训练模型目录 | ModelScope / HuggingFace Hub | 对接 |
| F | 传统 ML / 推荐算法 | scikit-learn、hmmlearn、python-crfsuite、mlxtend、DeepCTR / FuxiCTR | 用成熟算法库，不手写算法 |
| F | 分布式训练 | PyTorch / DeepSpeed / Colossal-AI / Megatron / MindSpore / Paddle 等 | 已有框架，做 launcher 胶水 |
| G | 镜像 | Jupyter Docker Stacks、NVIDIA CUDA 镜像、MLflow / KServe sklearnserver | 基于成熟基础镜像 |
| H | JWT / 分流 / 指标 | Istio、Prometheus、TensorBoard、Open-WebUI | 集成 |
| I | vGPU / 国产卡 | HAMi、厂商 device-plugin | 集成 |
| I | 边缘 / Serverless | KubeEdge、Virtual Kubelet（阿里云 ECI / 腾讯云 EKS 虚拟节点） | 集成 |
| I | 存储类型 | ceph-csi、gluster-csi、云厂商 CSI | 集成 |
| I | 国产元数据库 | SQLAlchemy 现有方言（OceanBase MySQL 协议、KingBase PG 协议、sqlalchemy-dm） | 复用方言 |
| J2 | ETL 数据分析引擎 | DuckDB、Polars、scikit-learn（引擎内核）；DataX / SeaTunnel（连接器） | 集成；不自研算子执行引擎 |
| J3 | IM 机器人 | wechatpy（MIT）、钉钉官方 SDK | 集成 |
| J3 | Agent 配置 | LangChain（MIT）工具调用 | 集成；不自研 agent 框架 |
| K | 标注 | LabelStudio（Apache-2.0）、label-studio-sdk | 集成；平台只做薄适配 |

## 8. 实施顺序

1. 集成者：计费基础（5.0）+ 迁移 → dev 库升级。
2. 第一波（并行）：WP-B1、WP-B2、WP-D、WP-E、WP-K；集成者并行做 WP-C、WP-I。（WP-A 已按用户裁决取消）
3. 第二波（并行）：WP-F 五个子包。
4. 第三波（并行）：WP-G、WP-J2、WP-J3、WP-H（仅 JWT / 分流 / 指标 / TensorBoard / 镜像保存 / ml-server，不含网关 sidecar 镜像）。
5. 集成：接线（注册/菜单/配置/迁移链/种子合并）、前端 bundle 重建、全量回归、文档行级刷新。
