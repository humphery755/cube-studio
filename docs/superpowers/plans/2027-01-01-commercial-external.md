# 商业版与仓库外功能补齐计划（2027-01-01）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans / subagent-driven-development to implement task-by-task. Steps use checkbox (`- [ ]`) syntax.
> 设计：`docs/superpowers/specs/2027-01-01-commercial-external-design.md`。用户指令：「仓库外和商业版功能都要实现」。

**Goal:** 按设计 §3 的 13 个工作包补齐 B 栏商业版/仓库外未实现项与 A 栏原占位裁决项，平台侧能力真实可用，外部依赖项交付可执行代码且不伪造联调。

**Tech Stack:** Flask-AppBuilder 4.x + SQLAlchemy 1.4 / alembic / unittest / React 17 + antd 4（主前端）/ FastAPI（独立网关与算子运行时）/ job-template launcher。

## Global Constraints

- 每条目 TDD：先失败测试 → 实现 → 绿；单文件 ≤1000 行；新逻辑外置新模块，原始文件只留最小接线。
- 铁律：禁止 catch-and-swallow / 静默降级；配置缺失显式报错；测试失败先查根因。
- 共享文件由集成者接线（设计 §2）；子代理只创建新文件并给出接线清单；种子改动走补丁文件。
- 迁移 revision 已分配，`down_revision` 暂指 `f8a9b0c1d2e3`，集成时串成单链；禁止子代理跑 `myapp db upgrade` / `flask init` / `npm run build` / docker 构建 / `git commit`。
- 不触碰工作树既有 WIP；环境受限项不伪造验证。
- commit 由集成者按工作包执行：中文 Conventional Commits，只 add 本包产出文件。

---

## 0. 计费基础（集成者）

- [ ] 0-1 测试先红：`myapp/tests/utils/test_billing_foundation.py`（Pod.price/duration、Bill 字段、MyUser 余额读写）
- [ ] 0-2 实现 `myapp/models/model_pod.py`、`myapp/models/model_bill.py`、`MyUser.get_balance/add_balance/deduct_balance`
- [ ] 0-3 迁移 `a0b1c2d3e4f5` + `myapp/tests/migrations/test_migration_a0b1c2d3e4f5.py`；dev 库 `db upgrade`
- [ ] 0-4 commit：`feat(billing): pod 计量与 bill 账单基础模型 + 用户余额`

## A. 大模型网关（WP-A）

- [ ] A-1 测试先红：`myapp/tests/utils/test_llm_gateway_*.py`（认证/黑白名单/限速/额度/模板/映射/固化/重试/用量/监控）、`myapp/tests/views/test_llm_ingress.py`、`test_llm_key.py`
- [ ] A-2 模型 `model_llm_ingress.py`（Ingress/IngressLog/LlmKey/TokenModel）+ 迁移 `a1b2c3d4e5f7`
- [ ] A-3 引擎 `myapp/utils/llm_gateway/`（纯 Python）
- [ ] A-4 视图 `view_llm_ingress.py` / `view_llm_key.py` / `view_token_model.py`
- [ ] A-5 页面 `pages/TokenModelMarket`、`pages/MyTokenKey` + api 模块
- [ ] A-6 接线（注册 / 匿名白名单 / 菜单 / routerConfig / 配置）+ 全量回归 + commit

## B1. 计量计费 / 账单 / 发票 / 充值 / 配额（WP-B1）

- [ ] B1-1 测试先红：`myapp/tests/utils/test_billing_*.py`、`myapp/tests/views/test_bill_recharge.py`、`myapp/tests/tasks/test_day_bill.py`
- [ ] B1-2 模型 `model_invoice.py` + Quota 历史总和字段 + 迁移 `b1c2d3e4f5a6`
- [ ] B1-3 工具 `myapp/utils/billing/`（pricing/metering/day_bill/recharge/quota_scenes）
- [ ] B1-4 采集 `myapp/tools/watch_pod.py`；定时 `myapp/tasks/billing.py`（task.day_bill）
- [ ] B1-5 视图 `view_pod.py` / `view_bill.py` / `view_invoice.py` / `view_recharge.py`
- [ ] B1-6 页面 `pages/Recharge`；接线（注册 / 菜单 / beat / PRICE_FUN 等配置 / 配额 6 场景）+ 回归 + commit

## B2. 算力租赁 / 存储租赁 / 算力市场（WP-B2）

- [ ] B2-1 测试先红：`myapp/tests/utils/test_rental_*.py`、`myapp/tests/views/test_rental.py`
- [ ] B2-2 模型 `model_rental_instance.py` / `model_storage_lease.py` + 迁移 `b2c3d4e5f6a7`
- [ ] B2-3 工具 `myapp/utils/rental/`（instance/market/billing/storage）；定时 `myapp/tasks/rental.py`
- [ ] B2-4 视图 `view_rental.py` / `view_storage_lease.py`
- [ ] B2-5 页面 `pages/ComputeLeasing`、`pages/StorageLease`；接线（注册 / 菜单 / 配置）+ 回归 + commit

## C. 多租户隔离（WP-C，集成者）

- [ ] C-1 测试先红：`myapp/tests/utils/test_tenant.py`（三级可见范围、开关关零变化、org 只读）
- [ ] C-2 `myapp/utils/tenant.py` + `MyUser.is_system()` + `ENABLE_MULTI_TENANT`
- [ ] C-3 各视图 `*_Filter` 接线 + 回归 + commit

## D. 血缘 / 大屏 / 模型定义 / 监控页（WP-D）

- [ ] D-1 测试先红：`myapp/tests/utils/test_blood.py`、`myapp/tests/views/test_blood.py`、`test_dashboard.py`、`test_model_define.py`、`test_monitor.py`
- [ ] D-2 `myapp/utils/blood.py` + `view_blood.py`；`view_dashboard.py` + `utils/py/py_dashboard.py`
- [ ] D-3 `model_model_define.py` + `view_model_define.py` + 迁移 `d1e2f3a4b5c6`
- [ ] D-4 `view_monitor.py` + npu 看板 / vGPU exporter 清单
- [ ] D-5 页面 `pages/Blood`、`pages/Dashboard`、`pages/ModelDefine`、`pages/Monitor`；接线 + 回归 + commit

## E. AIHub（WP-E）

- [ ] E-1 测试先红：SDK 单测（`aihub/src/tests/`）、算子单测（`job-template/job/aihub/tests/`）、`myapp/tests/utils/test_aihub_actions.py`、`myapp/tests/views/test_aihub_oneclick.py`、`test_automl.py`
- [ ] E-2 SDK `aihub/src/cubestudio/`（request/dataset/train/aihub.model/aihub.web/docker）+ 参考应用 `aihub/deep-learning/app1/`
- [ ] E-3 算子 `job-template/job/aihub/` + 种子补丁（aihub-register / aihub-inference）
- [ ] E-4 平台侧 `aihub_actions.py` / `aihub_deploy.py` / `automl.py` / `chat_aihub.py` / `view_automl.py` / `model_automl.py` + 迁移 `e1f2a3b4c5d6`；`view_aihub.py` 一键端点与卡片
- [ ] E-5 接线（注册 / 菜单 / cli 装载 / 对话 aihub 分支）+ 回归 + commit

## F. 商业版悬空算子（WP-F，五个子包并行）

- [ ] F1a 分布式框架 13 目录；F1b 大模型工程 14 目录；F2a CV/语音/NLP 7 目录；F2b 传统 ML 12 目录；F2c 推荐模型 9 目录
- [ ] 每个子包：目录（Dockerfile/build.sh/README/入口/tests）+ 种子补丁 `patches/2027-01-01-<子包>.json` + 契约测试 `myapp/tests/admin/test_operator_seeds_<子包>.py`
- [ ] 集成：合并种子补丁、`flask init` 装载校验、回归、commit

## G. 镜像族（WP-G）

- [ ] G-1 测试先红：`myapp/tests/admin/test_image_recipes.py`（配方存在性 / buildx 多架构 / 矩阵参数 / tag 约定）
- [ ] G-2 `images/serving/ml/`；多环境 notebook 配方 + `build-matrix.sh`；`images/ubuntu-gpu/build-matrix.sh`
- [ ] G-3 ARM 配方与多架构构建脚本；`dev/common/build.sh`；`images/README.md` 目录
- [ ] G-4 接线（`INFERNENCE_IMAGES` / `NOTEBOOK_IMAGES`）+ 回归 + commit

## H. 推理服务增强（WP-H）

- [ ] H-1 测试先红：`myapp/tests/utils/test_inference_sidecar.py`、`test_inference_traffic.py`、`myapp/tests/views/test_inference_jwt.py`、`test_tensorboard.py`、`test_notebook_image.py`
- [ ] H-2 `inference_sidecar.py` + `inference_sidecar_mixin.py` + `images/serving/llm-gateway/`
- [ ] H-3 `inference_traffic.py` / `inference_metrics.py` / `tensorboard.py` / `notebook_image.py`；L49-7 补缺
- [ ] H-4 接线（mixin 多继承 / 部署链路）+ 回归 + commit

## I. 国产算力 / 边缘 / Serverless / 国产库 / 存储类型（WP-I，集成者）

- [ ] I-1 测试先红：`myapp/tests/utils/test_gpu_resource_map.py`、`test_cluster_mode.py`、`test_storage_volume_types.py`、`test_meta_db_dialects.py`
- [ ] I-2 `GPU_RESOURCE_MAP` 14 项 + `GPU_NONE` + vGPU 驱动类型消费；MIG/vNPU/vDCU
- [ ] I-3 边缘集群模式 + Serverless 集群类型 + 节点标签白名单 + KubeEdge 清单
- [ ] I-4 国产元数据库方言配置面；存储盘类型挂载
- [ ] I-5 回归 + commit

## J2. ETL 内置数据分析引擎（WP-J2）

- [ ] J2-1 测试先红：算子单测（`images/data-analysis/tests/`）、`myapp/tests/views/test_etl_data_analysis.py`
- [ ] J2-2 `view_etl_pipeline_data_analysis.py` + `myapp/utils/k8s_data_analysis.py`
- [ ] J2-3 `images/data-analysis/`（runner + 47 算子）
- [ ] J2-4 接线（引擎 choices）+ 回归 + commit

## J3. IM 机器人 / 多语言 / Agent 配置 / 任务推荐（WP-J3）

- [ ] J3-1 测试先红：`myapp/tests/views/test_chat_im_bots.py`、`myapp/tests/utils/test_chat_agent.py`、`test_job_template_recommend.py`、`myapp/tests/admin/test_locales.py`
- [ ] J3-2 `view_chat_dingtalk.py` / `view_chat_wework.py` / `view_chat_wechat.py` / `im_crypto.py`
- [ ] J3-3 8 国语言资源（前端 locales + 后端 po）；`model_chat_plugin.py` / `view_chat_plugin.py` / `chat_agent.py`；`job_template_recommend.py`
- [ ] J3-4 接线（注册 / 菜单 / LANGUAGES）+ 回归 + commit

## K. 标注平台平台侧管理（WP-K）

- [ ] K-1 测试先红：`myapp/tests/utils/test_label_studio_client.py`、`myapp/tests/views/test_labelstudio_manage.py`
- [ ] K-2 `label_studio_client.py` + `model_label_studio.py` + `view_labelstudio.py` + 迁移 `c1d2e3f4a5b6`
- [ ] K-3 接线（注册 / 菜单）+ 回归 + commit

## Z. 集成收尾

- [ ] Z-1 迁移串成单链 + dev 库 `db upgrade` + schema 核对
- [ ] Z-2 种子补丁合并 + `flask init` 装载校验
- [ ] Z-3 主前端 bundle 重建（含 distChat 备份）+ `git add -f` 产物
- [ ] Z-4 全量回归（`myapp/tests/**` + `tests/run_sh_test.sh`）
- [ ] Z-5 文档行级刷新：`03-缺口清单.md`、`07-功能全集重组清单.md`、`10-遗留问题处理记录.md`、`CLAUDE.md`、`MEMORY.md`
