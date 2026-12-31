# 卷尾批次：功能核查残留项补齐设计（overlay 同步 / RDMA 下发 / 成员可用资源组）

> 日期：2026-12-31。依据：`docs/功能核查/03-缺口清单.md` 2026-12-29 行级改判后仍标 🟡 的**可实现残留**
> （排除占位裁决、环境受限档、仓库外对接与商业版切除项），逐条对当前 working tree 核码后立项。

## 范围裁定

| 来源 | 残留描述（03 原文） | 裁定 |
|---|---|---|
| L27-2 / L27-3 / L65-6 | k8s overlay configmap 覆盖面未同步（overlays/config/project.py 推送仍 pass、登录无锁定/明文 print；config.py 漂移到旧版），prod 部署不生效 | **R1 实现** |
| L49-4 | 单任务 debug/run 与 notebook 的 pod 未注入 RDMA 环境变量（仅分布式 pipeline 路径可达） | **R2 实现** |
| L28-1 | Project_User.org 无消费点（任务/Notebook 创建时按可用资源组过滤未实现） | **R3 实现** |
| 10 §3 剩余建议 2 | chat-plugin（Agent 配置）菜单后端缺失 | 维持禁用：无官方文档/无规格/前端零引用，无依据自研（记档） |
| 10 §3 剩余建议 4 | scheduler-policy-config.json 孤儿配置 | 维持不接：G2-4 已裁决 binpack 走 Volcano 路径、「改全局调度器风险大于收益」；该文件为已废弃 v1 Policy API（k8s 1.23+ 移除），留作参考（记档） |
| 缺陷台账备注 | M6 网关菜单 disabled / 用户删除入口缺失 / AIHub 一键操作 / 多语言菜单跟随 | 核实后刷新：M6=已实现（网关为镜像非菜单）、用户删除=已实现（G1-4）、AIHub=仓库外/商业版、多语言=裁决（凭据 po 空壳，如实标注） |
| L29-2 | 菜单可见性仍 is_admin 二值，未由 RBAC 矩阵驱动 | 维持现状：设计 G1-5 明示「消费 G1-1，待放量」，ENABLE_RBAC 默认关；RBAC 放量批次再做（记档） |
| L29-1 / L36-1 | 组织架构（部门层级）、配额管理对象与界面 | 设计未立项（G1-1/G2-3 未含），维持残留记录，不扩范围 |
| L41-1 / L45-5 / L68-1 / L38-2 / L40-1 / L48-x / L78-x / L82-1 | 环境受限/按需档/裁决降级 | 不翻案 |

## R1. k8s overlay configmap 同步（含漂移守卫）

**问题**：`install/kubernetes/cube/overlays/config/{config.py,project.py}` 经 configmap `kubeflow-dashboard-config`
以 subPath 覆盖镜像内 `/home/myapp/myapp/{config.py,project.py}`（`base/deploy-backend/schedule/watch/worker.yaml`）。
两处手工双写已漂移：overlay `project.py` 是旧 fork（四个推送函数 `pass`、登录明文 `print(password)`、无失败锁定、
无 `WORKSPACE_HOST_PATH`/增量样例下发）；overlay `config.py` 缺 beat 任务（task.cronhpa/reconcile）、
LLM 推理镜像（vllm/ollama/triton-llm/mindie）、`MAX_PARALLEL_TASK_*`、`RDMA_RESOURCE_NAME`、`PUSH_ALERT_TOKEN`、
`NOTEBOOK_EXPIRE_REMIND_DAYS/RENEW_DAYS`、`TASK_APPROVE_RECEIVERS` 等——prod 跑的是旧行为。

**方案（根因：双写无守卫）**：
- `install/kubernetes/cube/overlays/sync_config.py` 同步脚本：overlay `config.py` = `myapp/config.py`
  全文仅替换两块 `overlay-only` 标记块（运维编辑的 `CLUSTERS` 块、生产默认 `LABEL_STUDIO_URL/HOST`）；
  `project.py` ← `myapp/project.py`；`entrypoint.sh` ← `install/docker/entrypoint.sh`（保持可执行位）。
- 守卫单测 `myapp/tests/admin/test_k8s_overlay_sync.py`：三个文件与「源 + 标记块」逐字节一致 + config 可编译 +
  关键键（推送/锁定/beat/LLM 镜像等）在 overlay 命名空间内存在且与主值一致（允许标记块内两键不同）。

**验收**：单测先红（当前漂移）后绿；`python install/kubernetes/cube/overlays/sync_config.py` 幂等；再次改主文件不跑同步则单测红并提示同步命令。

## R2. 单任务 debug/run 与 notebook 的 RDMA 下发

**问题**：`resource_rdma` 仅在 `view_pipeline.py:435-438` 拼进分布式路径容器 env；`view_task.run_pod`
（→`create_debug_pod`→`make_pod`）与 `view_notebook.py` 两处（→`make_pod`/`create_debug_pod`）既无 env
也未向 pod spec 申请扩展资源，launcher 侧消费端（env 两项 + `requests/limits[RDMA_RESOURCE_NAME]=N`）在单 pod 路径无入口。

**方案**：
- 新模块 `myapp/utils/rdma.py`：`parse_rdma_count`（非法值显式报错）、`rdma_env_items(count)`
  （`[('KFJ_TASK_RESOURCE_RDMA', n), ('RDMA_RESOURCE_NAME', name)]`，申请数非 0 时恒下发）、`rdma_resource_requests(count)`
  （count>0 且 `RDMA_RESOURCE_NAME` 未配置 → 返回 `{}` 并记 WARNING，对齐 pipeline 既有契约
  `test_pipeline_gpu_env.test_rdma_env_when_config_empty`：env 恒下发、扩展资源申请依赖配置；已配置 → `{name: count}`）。
- `py_k8s.make_container` / `make_pod` / `create_debug_pod` 增可选参数 `resource_rdma=''`（默认零行为变化），在资源对象上追加
  RDMA requests/limits（与 launcher 293-295 行同语义）。
- `view_task.run_pod`：env 追加 RDMA 项并传 `resource_rdma`；`view_notebook` 两处 pod 创建：env dict 追加并传参；
  `view_pipeline` 分布式路径改用 `rdma_env_items`（行为与既有契约一致）。

**验收**：单测覆盖（1）count 解析/非法值；（2）未配 `RDMA_RESOURCE_NAME` 且 count>0 → env 仍含两项、不申请扩展资源且记 WARNING；（3）`make_container`
产物 requests/limits 含 RDMA 资源（mock k8s）且未申请时零变化；（4）notebook/单任务 env 构建含两项 env（回归既有用例）。

## R3. Project_User.org 消费点（任务/Notebook 创建时资源组过滤 + 校验）

**问题**：`Project_User.org`（「该成员在该项目组可用的资源组」）仅进表单可提交，无任何消费点；
项目组 `expand.org` 已按 `org In (...)` 约束调度，但成员被限制到子集时仍可落到项目组内任意资源组。

**方案**：
- 新模块 `myapp/utils/resource_group.py`：
  - `project_orgs(project)`：`expand.org`（单值/列表/逗号串）→ 有序去重列表，空→`['public']`；
  - `allowed_orgs(project, user)`：admin/无 Project_User 行/行 org 为空 → 项目组 orgs；否则 `行.org ∩ 项目组 orgs`；
  - `selector_orgs(node_selector)`：解析 `org=` 项（逗号分隔）；
  - `resolve_task_org(project, user, requested_orgs)`：请求为空 → `allowed_orgs`；请求非空 → 不在 `allowed_orgs` 内则
    `MyappException`（文案含可用资源组列表）；返回生效 org 列表。
- 模型：`Task.org`、`Notebook.org`（String(200)，默认 `''`，Alembic 迁移，存量行空 = 零行为变化）。
- 调度：`Task.get_node_selector` / `Notebook.get_node_selector` 合并 `self.org`：与项目组 selector 的 `org=` 项取交集
  （self.org 为空则原样项目组约束）。
- 表单/接口：`view_task`、`view_notebook` 的 add/edit 表单增 `org` 字段（SelectField，`pre_add_web`/`pre_update_web`
  按当前用户可用资源组动态生成 choices，可输入）；`pre_add`/`pre_update` 校验并落 `item.org`。

**验收**：单测覆盖（1）成员 org 子集过滤与越权拒绝（双向：已授权放行 + 未授权 400 文案）；（2）admin/未配成员行
放行（回退路径）；（3）`Task/Notebook.get_node_selector` 合并交集（`org=a` 与项目 `a,b` → `org In (a)`；空 → `org In (a,b)`）；（4）迁移 up/down。

## R4. 文档刷新与裁决记档

- `docs/功能核查/03-缺口清单.md`：L27-2/L27-3/L65-6（R1）、L49-4（R2）、L28-1（R3）行级刷新；
- `docs/功能核查/10-遗留问题处理记录.md`：§3 剩余建议核实结论（chat-plugin / scheduler-policy / 商业版比对）；
- `docs/测试用例/缺陷与待授权清单.md`：备注区按核实结果刷新（M6/用户删除已实现、AIHub 外部、多语言裁决）；
- `docs/测试用例/能力入口地图.md` 相应行（多语言不跟随标注保留）。

**验收**：文档与代码状态一致，未关闭项均有理由与来源。
