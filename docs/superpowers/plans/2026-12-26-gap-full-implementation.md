# 功能核查缺口 一次性实现总计划（M 域 + G 域 + D3）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 按 `docs/功能核查/11-缺口需求设计/` 四域已验收设计，一次性补齐剩余 36 项缺口（M1-M11、G1-G5 二十四项、D3），不做阶段划分。

**Architecture:** 8 个批次、每批一个执行代理（同文件域串行、不同文件域并行）；条目级目标行为/接口/验收以四域设计文档为唯一 spec（本计划不复制，只锁批次边界、文件白名单与跨批接口契约）；每条目 TDD（先失败测试后实现）、独立 commit。

**Tech Stack:** Flask-AppBuilder + SQLAlchemy 1.4（禁升 2.x）/ React 17 + antd 4 + mobx / celery beat / argo workflow / unittest（`source .env.local` 后按 `myapp/tests/<域>/` 分域跑）。

**Spec:** `docs/功能核查/11-缺口需求设计/03-模型.md`（M1-M11）、`docs/功能核查/11-缺口需求设计/04-管理.md`（G1-G5）、`docs/功能核查/11-缺口需求设计/01-数据集.md`（D3）。

## Global Constraints

- 工程铁律：禁止 catch-and-swallow/静默降级；系统错误（网络/基础设施）快速上抛，业务降级（查无数据/不支持引擎）返回明确文案；错误必须可从响应/日志定位。
- 单文件 ≤1000 行：`view_inferenceserving.py`/`view_chat.py` 已接近上限，新逻辑外置 mixin/utils 模块（先例：`chat_media_mixin.py`），原始文件只留最小接线。
- 少改原始文件：新功能优先新文件；`home.py` 菜单只追加本批条目的行；`config.py` 只追加本批配置块；`views/__init__.py` 只追加 import 行。
- 每条目 TDD：先写失败测试（`myapp/tests/<域>/test_*.py` 或算子目录 `tests/`），确认红，实现，确认绿，再 commit。commit 中文 Conventional Commits + `Co-Authored-By: Claude Code <noreply@anthropic.com>`，只 add 本条目产出文件。
- 测试运行：`bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/<域>/test_xxx.py'`；算子 `cd job-template && PYTHONPATH=job/<名字> ../.venv/bin/python -m unittest discover -s job/<名字>/tests`；前端 `cd myapp/frontend && npx tsc --noEmit`（组件测试无基建时记档跳过）。
- 环境受限项处理口径：**代码/配置面先行 + mock 单测**，不伪造真实验证；README/种子 describe 注明「环境受限档」。涉及：M4 的 mindie、G1-3（IdP）、G4-7（Hadoop）、G4-8（NPU）、G5-2（PG 实例）、D3（DM 库）、G2-4 的 HAMi vGPU。
- 占位项不做（裁决在案勿翻案）：G1-6 多租户、G2-6 边缘集群、计费族、数据血缘（D11）、8 国语言资源量（G5-3 只补 po→mo 编译环节）。
- 种子 JSON（myapp/init/*.json）语义 add-only：改存量行必须条目级 `force_update: true`。
- 镜像类改动（M6/M10/M11/G4-5/6/7）：只交付 Dockerfile/build.sh/源码与单测，**不在本次会话构建镜像**（构建需联网且耗时长，验收口径=构建脚本正确性+单测）。

## Review Focus

1. **RBAC 激活的全局回归**（G1-1）：开关关闭时全接口行为必须与现状逐字节一致（回退路径）；非 admin「已授权放行+未授权 403」双向矩阵，仅测拒绝会漏 Gamma 空授权事故 → B4 的 RBAC 任务必须含双向用例。
2. **G2-4 get_gpu 语义扩展的 14 处调用点回归**：`core.get_gpu` 接受 `-1`/厂商组合后，全部既有非负整数路径行为不变 → 该任务必须跑 views/tasks/utils 三域全量回归。
3. **M3 cronhpa 与 hpa 双写振荡**：cronhpa 生效直写 replicas 时若服务同时配 hpa 会振荡 → 保存时互斥校验测试必须覆盖「同时配置被拒」。
4. **种子 force_update 覆盖存量**（M7/init-chat）：add-only 语义下未加 force_update 的改动对存量行静默无效 → 种子任务必须有「改后重跑 init 行实际更新」的断言。
5. **M8 前端重建的降级边界**：chatgpt-web 上游协议若与平台后端差异过大，按设计记档降级为「仅后端 truncate」，不得半成品替换 distChat 静态资产 → 重建任务先做协议评估 spike，评估不过走降级分支。

## 批次总览与依赖

| 批 | 条目 | 文件白名单（主战场） | 并行组 |
|---|---|---|---|
| B1 模型·推理服务族 | M4→M2→M3→M1→M5 | view_inferenceserving*.py、model_serving.py、py_k8s.py(create_deployment)、frontend/src/pages/ 推理相关、config.py（INFERNENCE 块）、views/__init__.py、home.py | 组1（与 B2 并行） |
| B2 模型·算子自研 | M10、M11 | job-template/job/nlp-process/**、job-template/job/paddleocr-vl/**、init-job-template.json、myapp/tests/admin 种子测试 | 组1 |
| B3 模型·chat/safety | M6→M9→M7→M8 | images/serving/llm-safe-stream/**、model_chat.py、view_chat.py+新 mixin、init-chat.json、init-pipeline.json、init-aihub.json、migrations | 组2（与 B4 并行） |
| B4 管理·权限族 | G1-2、G1-4、G1-5、G1-3、G1-1 | security.py、view_user*.py、view_team.py、baseApi.py（解注释）、cli.py、myapp/tests/views+admin | 组2 |
| B5 管理·资源族 | G2-1→G2-2、G2-3、G2-5、G2-4 | view_node.py(新)、model_storage.py(新)、view_storage(新)、core.py、py_k8s.py、view_total_resource.py、view_task/view_pipeline(资源字段)、config.py、home.py | 串行 |
| B6 管理·通知运维族 | G3-1→G3-2→G3-3→G3-4→G3-5→G3-6 | myapp/utils/push.py(新)、model_message.py(新)、view_message(新)、model_approval(新)、view_approval(新)、project.py(接线)、view_pipeline(immutable)、view_total_resource(统计区块)、baseApi.py(upload_files)、schedules.py、frontend 首页/消息页、config.py、home.py | 串行 |
| B7 notebook 族 | G4-1、G4-2、G4-3、G4-9、G4-5/6/7、G4-8 注记 | view_notebook.py、model_notebook.py、schedules.py、frontend notebook 表单、images/jupyter*/、install/kubernetes/jumpserver(新) | 串行 |
| B8 基础能力 | G5-1、G5-2、D3、G5-3 | install/kubernetes istio TLS、create_db.py、check_tables.py、migrations 12/18 方言分支、myapp/utils/sqllab 引擎注册、run.sh(po→mo) | 最后 |

依赖（00-索引在案）：B1 内 M4 先行于 M2/M3/M1/M5；B3 内 M6 先行于 M9；B3 的 M7 依赖 B1 的 M4 落地（种子引用 service_type——组 1 先于组 2 满足）；B4 内 G1-1 最后；B5 的 G2-1 → B7 的 G4-3；B6 的 G3-1 → G3-2/G3-3 与 B7 的 G4-2 提醒。

---

### 批次 B1：模型域·推理服务族（M4→M2→M3→M1→M5）

**Spec:** 03-模型.md M1-M5 全文（条目内目标行为/接口/验收逐条执行）。

**Interfaces:**
- M4 产出：`config.py` INFERNENCE_IMAGES/ENV/PORTS/METRICS/HEALTH 配置块 + `ENABLE_INFERENCE` 开关（空=全开放）+ view_inferenceserving service_type choices 11 类（去商业版后缀）；后续 M1/M5 与 B3-M7 直接引用该枚举。
- M2 产出：`POST /inference_modelview/api/rollback/<version_id>`（以历史版本完整配置重部署+复用原域名，产生新版本记录不覆盖历史）。
- M3 产出：`model_serving.cronhpa` JSON schema 保存校验 + 替换现有表单 Regexp + beat 任务 `task.cronhpa`（每 5 分钟，跨天区间支持）+ hpa/cronhpa 互斥校验。
- M1 产出：前端路由测试面板页（chat 类参数表单+流式响应渲染+耗时/状态码；非 chat 类通用 JSON body）+ 后端透传代理端点 + 列表行操作入口。
- M5 产出：推理服务行操作「创建 chat 场景」——跳转 chat 场景创建页预填 `service_config.llm_url=http://<服务名>.<namespace>:8000/v1/`（纯前端跳转+预填，无新后端）。

**验收:** 03-模型.md 各条「验收」段；mindie 两类为环境受限档（choices 在列+配置块完整+单测 mock，不做真实部署）。

### 批次 B2：模型域·算子自研（M10、M11）

**Spec:** 03-模型.md M10/M11；官方参数表在 `cube-studio-docs/docs/05-任务模板/02-数据处理.md` nlp-process 节——执行代理必须先读该文档再定参数契约。

**Interfaces:**
- M10 产出：`job-template/job/nlp-process/` 9 个运行文件（clean-data/replace-data/filter-data/analyze-data/markdown-to-qa/expand-qa + question-generation/question-answer-generation/question-answer-extension）+ tests/ + Dockerfile + build.sh；种子 9 条 force_update（args 按官方参数表、describe 去商业版、image 对齐 build.sh 产物名）。剔除官方死参 `--perplexity`。
- M11 产出：`job-template/job/paddleocr-vl/`（start.py：PDF/图片/DOCX/HTML→Markdown、防 OOM 缩放重试、多页拼接为单份）+ tests（小图样例）+ Dockerfile + build.sh + 种子 force_update。

**验收:** 种子契约测试（gitpath 落地/args 非空与官方参数表一致/describe 无商业版）；算子单测对样例输入跑通产出官方约定格式；LLM 依赖算子未配 API_URL 显式报错非零退出。

### 批次 B3：模型域·chat/safety/示例（M6→M9→M7→M8）

**Spec:** 03-模型.md M6-M9。

**Interfaces:**
- M6 产出：`images/serving/llm-safe-stream/`（FastAPI：`/api/v1/safety-check` + `/health` + Gradio Playground + OpenAI 兼容流式代理；扫描器阈值矩阵照官方——输入 BanSubstrings/BanTopics 0.8/PromptInjection 0.8/ZhToxicity 0.8，输出 BanTopics 0.4/Sensitive 0.0/MaliciousURLs 0.6/银行卡 Luhn）+ tests（注入 prompt 输入侧拦截/PII 输出侧拦截/阈值经请求覆盖）。实现层：llm-guard 可 import 则用之，否则内置等语义扫描器（regex+关键词+Luhn 自研；模型类毒性检测标可选依赖档）。
- M9 产出：Chat 模型补 6 布尔字段（alembic 迁移）+ 行为分支接线（enable_asr/enabled_ocr 接 chat_media 既有能力、enabled_upload_file→service_config.upload_url、enabled_safety_detection→safety_url、enabled_search→search_url 拼 `{{search}}`、enabled_thinking 透传 reasoning_content）；未配置所依赖后端显式报错文案。
- M7 产出：init-pipeline 增 model-download→deploy-service[vllm] 示例流水线（qwen2/chatglm4/deepseek 三模型，force_update）+ init-chat 对应场景 llm_url force_update 指向示例服务名 + init-aihub 三卡片 images 补 vllm 镜像。
- M8 产出（后端先行）：`POST /chat_modelview/api/truncate/<session_id>`（body `{keep: N}` 截断 Redis 会话历史，可选同步删对应 ChatLog 行）；前端先做协议评估 spike（上游 chatgpt-web 源码 vs 平台后端契约），可行则重建入库替代 distChat，不可行则记档降级仅交付 truncate 后端。

### 批次 B4：管理域·权限族（G1-2、G1-4、G1-5、G1-3、G1-1）

**Spec:** 04-管理.md G1 各条。**顺序：G1-1 最后**（横切面灰度）。

**Interfaces:**
- G1-2：密码 validators（≥8 位+字符类别）；连续失败 5 次锁定 30 分钟（消费 fail_login_count）；移除登录 print 明文与用户详情 password 列暴露。
- G1-4：expand.org 单值→列表（node_selector 拼 `org in (a,b)`）；Project_User.org 进 add/edit 表单；User 视图补 can_delete+删除校验（有在跑 notebook/task/service 归属拒绝、无归属可删且历史 created_by 置空、级联删 project_user）。
- G1-5：_muldelete、notebook stop_all/muldelete 等批量清理 action 补 @event_logger.log_this；失败请求落日志（log_this 换 try/finally 语义，状态可区分）。
- G1-3（环境受限）：AUTH_TYPE 配置化解除 AUTH_DB 硬限制（config.py + overlay 同步；mock 单测 AUTH_OID/AUTH_LDAP/AUTH_REMOTE_USER 三分支可初始化）。
- G1-1：config `ENABLE_RBAC`（默认 False=现状恒放行）；注册 MyRoleModelView；存量 Gamma+新增 Public 只读角色的初始授权矩阵种子（缺矩阵则激活即全员 403）；has_access/can_access 真实化（开关开时 admin 恒过、非 admin 按矩阵）；baseApi can_* 解注释（开关门禁）；双向回归矩阵（非 admin 各角色 × 核心接口的已授权放行+未授权 403）。

### 批次 B5：管理域·资源族（G2-1→G2-2、G2-3、G2-5、G2-4）

**Spec:** 04-管理.md G2 各条（G2-4 最后做，14 调用点回归矩阵）。

**Interfaces:**
- G2-1：`view_node.py`（列表实时读 k8s：名称/角色/标签/污点/资源容量/CPU·内存·GPU allocatable；label 编辑 action：调度类型/org 资源组/rdma/vgpu/share/train 场景；admin 门禁对齐 cluster 视图）+ 前端节点管理页 + home.py「机器管理」菜单。
- G2-2：`model_storage.py`+`view_storage.py`（类型首版 pvc/nfs 两类，按需档不出现在 choices；项目组绑定→expand.volume_mount 自动追加）+ `py_k8s.get_volume_mounts` 补 `(nfs)` 卷语法（job-template 客户端先例移植）+ home.py 存储资源菜单启用。
- G2-3：并行任务总和限制（config 全局默认+项目组 expand 覆盖；提交时聚合该用户/项目组在跑任务 CPU/MEM/GPU 求和校验，超限显式拒绝含当前用量与上限；G3-3 审批放行钩子留接口）。
- G2-5：view_total_resource query_list 支持 filters（项目组/用户真实过滤，非 admin 按参数收窄）；整体资源页增项目组×资源类型聚合表+echart；used_gpu 列经 py_prometheus 查 DCGM per-pod 指标回填。
- G2-4：get_gpu 接受 `-1`（共享，launcher 消费端在库）与「厂商,卡型」组合（config `GPU_RESOURCE_MAP`：nvidia/ascend/寒武纪/gcu 点名，缺省 nvidia 向后兼容）；任务高级参数 gpu_card_seq（如 `0,1`/`0-3`）→容器 env `CUDA_VISIBLE_DEVICES`（仅共享 -1 模式生效，describe 注明）；Task/Notebook 表单补 resource_rdma 字段→下发 `KFJ_TASK_RESOURCE_RDMA`/`RDMA_RESOURCE_NAME`；`VGPU_RESOURCE`/`VGPU_DRIVE_TYPE` 配置映射（HAMi 环境受限档）；**完成后 views/tasks/utils 三域全量回归**。

### 批次 B6：管理域·通知运维族（G3-1→G3-2→G3-3→G3-4→G3-5→G3-6）

**Spec:** 04-管理.md G3 各条。

**Interfaces:**
- G3-1：`myapp/utils/push.py`（config `PUSH_CHANNELS` JSON 渠道表；通用 webhook+企业微信/钉钉/飞书三预设按各自官方 markdown 协议）；project.py push_admin/push_message 真实化；**发送失败语义**：网络异常/超时/非 2xx=写 Message 失败态+ERROR 日志上抛，禁 WARN 后视为成功。
- G3-2：`model_message.py`（级别/标题/内容/来源/接收人/已读/状态-成功失败）+ `view_message.py`（`/message_modelview/api` 对齐 `__init__.py:276` 白名单预留）+ 前端消息列表页 + 首页未读轮询（消费 ENABEL_ALERT_HOMEPAGE）。
- G3-3：`model_approval.py`+`view_approval.py`（申请类型/关联对象/参数/stages JSON/当前阶段/状态；同意/拒绝/撤销 action，admin 或指定审批人）+ 消费点：任务超配额挂起待审批（`ENABLE_TASK_APPROVE` 默认关=行为不变）。
- G3-4：Pipeline.expand `immutable:true` 标记 + 固化任务流视图（列表+运行+复制出可编辑副本；编辑/删除显式拒绝）+ 管理菜单。
- G3-5：任务统计聚合接口（成功率/队列中/耗时分布）+ 整体资源页统计区块（断言与 pipeline 表对账一致；不做独立大屏页/widget 编排引擎）。
- G3-6：`POST /api/upload_files/`（multipart 目标目录参数；白名单/限额/路径穿越校验复用 dataset_files 工具）。

### 批次 B7：notebook 族（G4-1、G4-2、G4-3、G4-9、G4-5/6/7、G4-8）

**Spec:** 04-管理.md G4 各条。

**Interfaces:**
- G4-1：创建 notebook 平台生成随机 token（secrets）→ 启动命令 `--ServerApp.token=$JUPYTER_TOKEN` → 平台访问入口自动附带 `?token=`（体验不变）；移除 NO_AUTH=true。
- G4-2：task_delete_notebook 清理范围扩至全部过期（现仅 resource_gpu!='0'）；过期前 N 天推送提醒（消费 G3-1 push）；「续期」action 延长 expire。
- G4-3：项目组 expand 机器选择控件（数据源=G2-1 节点 label 多选）写 project.node_selector；notebook add/edit_columns 补 node_selector 字段（默认空=平台决定）。
- G4-9：`install/kubernetes/jumpserver/`（通用 sshd Deployment+轻量路由层：固定 NodePort，登录用户名 `<notebook名>-<owner>` 查 notebook 表校验归属转发 SSH_PORT；非本仓 notebook/非本人归属拒绝并记日志；经 k8s Service 访问 notebook SSH_PORT）+ 部署文档。
- G4-5/6/7（镜像层，本次不构建）：Dockerfile-ubuntu-conda 恢复 jupyterlab-git+jupyterlab-system-monitor 安装+zh-CN 语言包；可选镜像档 `jupyter-conda-claude`（claude CLI 安装+ANTHROPIC_BASE_URL 接入文档）；bigdata Dockerfile 补 hadoop/hive 客户端安装行+pyhive/impyla/hdfs 依赖（环境受限注记）。
- G4-8：昇腾经 GPU_RESOURCE_MAP 支持注记（B5 已落映射）；海光 DCU/沐曦占位注记进 images/README。

### 批次 B8：基础能力（G5-1、G5-2、D3、G5-3）

**Spec:** 04-管理.md G5 + 01-数据集.md D3。

**Interfaces:**
- G5-1：istio Gateway TLS manifest（443 证书 Secret 引用，overlay 提供 cert 路径参数）+ 业务 URL 生成按请求 scheme（grep 清 http:// 硬编码残留：inference_host_url 等）；内网穿透记部署文档项。
- G5-2：create_db.py/check_tables.py 按方言分支（mysql 反引号 vs pg 双引号——create_db 已有反引号转义先例）；迁移 12/18 mysql 方言参数条件化（mock 双分支单测）；dev MariaDB 全量回归不受影响。
- D3：sqllab 引擎注册补 dm（`dm+dmPython://user:pwd@host:5236/schema` URI 模板+dmPython 依赖注记）与 gauss（复用 postgres 方言）；环境受限档（无 DM/Gauss 库：注册+模板+mock 单测）。
- G5-3：run.sh dev install 与 prod 镜像构建补 `pybabel compile`（translations po→mo；幂等，无 po 变更不重编）。

## 执行方式

用户已授权无人值守自主模式：subagent-driven——组 1（B1∥B2）、组 2（B3∥B4）两批并行，B5-B8 串行；主会话逐批验收（测试绿+commit 边界+抽查 diff）后派下一批；全部完成后六域全量回归 + 前端 tsc + run_sh_test + 记档（MEMORY.md + 03-缺口清单状态刷新）。

## 完成定义

36 项条目各有：失败测试→实现→绿→commit 在库；环境受限项有配置面+mock 单测+「环境受限档」注记；六域全量回归绿；`docs/功能核查/03-缺口清单.md` 对应行状态刷新（🟡/🔴→✅ 或注明环境受限档）。
