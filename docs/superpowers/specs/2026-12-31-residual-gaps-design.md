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

---

## 追加批次（2026-12-31 续）：R5-R8

> Stop hook 复核：L29-2/L36-1/L29-1 三项"设计未立项"残留与 vision 并发构建修复未做，按"未实现功能补实现"原则追加立项。

### R5. RBAC 菜单可见性（L29-2 残留 / 设计 G1-5「菜单权限控制消费 G1-1」）

**问题**：`home.py` `menu()` 对登录用户返回全量菜单，仅管理员专属项按 `is_admin` 置灰；`ENABLE_RBAC=true` 后接口已按 role→permission 矩阵 403，但菜单仍全量可见。

**方案**：新增 `myapp/views/menu_access.py`：菜单 `menu_type=="api"` 叶子的 `url` 按 `appbuilder.baseviews` 的 `route_base` 映射到 FAB 视图的 `class_permission_name`；`ENABLE_RBAC` 开且非 admin 时按 `sm.has_access('can_list', view_name)` 过滤（未授权叶子移除，子项全空的组一并移除）；前端路由/外链/iframe 不参与；未知 api url 保留（接口侧 403 兜底）。`home.py` `menu()` 末尾接 `apply_rbac_visibility(menu)`（开关关=逐字节不变）。

**验收**：单测（URL→视图名映射、纯过滤函数、Gamma/admin/开关关三态菜单端点）。

### R6. 配额管理对象与分配/查看界面（L36-1 残留）

**问题**：配额只有 config 全局默认 + 项目组 expand 覆盖 + MAX_TASK_* 自动收敛，无配额对象与分配/查看界面。

**方案**：
- `myapp/models/model_quota.py`：`Quota`（`quota` 表）— name、project_id（可空 FK）、user_id（可空 FK）、max_task_cpu/memory/gpu、max_parallel_cpu/memory/gpu（0=不限）、describe；scope 唯一（project,user 组合不可重复）。
- 配额解析（`utils/resource_quota.py` 扩展）：`get_quota_limits(project=None, user=None)` 优先级 = 用户配额（同项目+用户行）> 项目组配额（项目行）> 项目组 `expand.max_parallel_resources` > config 全局默认；`get_task_limits(project=None, user=None)` 单任务上限 = 配额行 max_task_* > config `MAX_TASK_CPU/MEM/GPU`；`enforce_task_limits(project, user, cpu, memory, gpu)` 单任务超限显式拒绝（含申请值与上限）。
- `myapp/views/view_quota.py`：`Quota_ModelView_Api`（`/quota_modelview/api`，admin 域）CRUD + `usage` 动作（`/quota_modelview/api/usage/<id>` 返回并行在跑用量，k8s 不可达显式上抛）+ `pre_add/pre_update`（非负、scope 唯一）；菜单「资源配置(管理员)」下「配额管理」。
- 接线：`check_parallel_quota` 传入 user 取上限；`view_task.pre_add` / `view_notebook.pre_add` 调 `enforce_task_limits`。
- 迁移 `e7f8a9b0c1d2`：create table quota。

**验收**：解析优先级/单任务拒绝（双向）/usage/k8s 不可达上抛/迁移 up-down 单测。

### R7. 组织架构：部门层级 + 成员归属（L29-1 残留）

**问题**：用户只有 `MyUser.org` 自由文本，无部门层级与成员归属模型。

**方案**：
- `myapp/models/model_department.py`：`Department`（`department` 表）— name（唯一）、parent_id（自引用 FK，可空）、describe、expand；`path`（"总部/研发/平台组"）；子部门关系。
- `MyUser.department_id`（可空 FK `department.id`）+ `department` 关系；`org` 自由文本保留不动。
- `myapp/views/view_department.py`：`Department_ModelView_Api`（`/department_modelview/api`，admin 域）CRUD；`pre_add/pre_update`（名称必填、父部门不得为自身或后代=防环）；`pre_delete`（有子部门或成员拒绝）；菜单「安全设置(管理员)」下「组织架构」。
- 用户视图（`view_user_role.py` / `security.py`）：`department_id` 进 add/edit/list/show（SelectField 选项=部门 path）。
- 迁移 `f8a9b0c1d2e3`：create table department + add `ab_user.department_id`。

**验收**：path/防环/删除保护（双向）/用户表单含部门/迁移 up-down 单测。

### R8. 前端构建互斥（vision 并发构建修复）

**问题**：并发 `run.sh` 构建共享 `myapp/static/appbuilder/*` 产物目录（`emptyDirSync`/`copyPublicFolder` 非原子），互相清空触发 `EEXIST mkdir` / 产物缺失（2026-12-31 复现）。

**方案**：`run.sh` 的 `dev_build_frontends` 与 `prod_build` 的前端构建段用 `flock` 非阻塞独占锁（`$DEV_RUNTIME_DIR/frontend-build.lock`），抢不到即 `die` 提示已有构建在进行；锁覆盖 distChat 备份/恢复。纯函数 + `tests/run_sh_test.sh` 用例覆盖。

**验收**：run_sh_test 新增锁用例（持锁时第二入口快速失败、释放后可获取）；既有 run_sh_test 全绿。
