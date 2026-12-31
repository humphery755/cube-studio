# 卷尾批次：功能核查残留项补齐计划（R1-R4）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans / subagent-driven-development to implement task-by-task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** 按 `docs/superpowers/specs/2026-12-31-residual-gaps-design.md` 补齐 03 缺口清单的三项可实现残留
（overlay 同步、RDMA 单 pod 下发、Project_User.org 消费点），并刷新核查文档与台账。

**Tech Stack:** Flask-AppBuilder + SQLAlchemy 1.4 / alembic / unittest（`bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/<域>/test_xxx.py'`）。

## Global Constraints

- 每条目 TDD：先失败测试 → 实现 → 绿 → commit；commit 中文 Conventional Commits，只 add 本条目产出文件（不触碰工作树既有 WIP）。
- 铁律：禁止 catch-and-swallow / 静默降级；配置缺失显式报错；单文件 ≤1000 行；新逻辑外置新模块，原始文件只留最小接线。
- 环境受限项不伪造验证；占位裁决不翻案。

---

### R1 overlay configmap 同步 + 漂移守卫

- [x] R1-1 测试先红：`myapp/tests/admin/test_k8s_overlay_sync.py`
      （project.py/entrypoint.sh 逐字节一致；config.py == 主文件替换 overlay-only 标记块；overlay config 可编译；
      关键键集合覆盖）
- [x] R1-2 实现 `install/kubernetes/cube/overlays/sync_config.py` 并执行，生成带标记块的 overlay `config.py`、
      同步 `project.py`/`entrypoint.sh`
- [x] R1-3 测试绿 + 幂等复跑验证（第二次执行无 diff）
- [x] R1-4 commit：`fix(k8s): overlay configmap 与镜像源同步 + 漂移守卫单测`

### R2 单任务 debug/run 与 notebook 的 RDMA 下发

- [x] R2-1 测试先红：`myapp/tests/utils/test_rdma.py`（parse/env/requests 契约 + make_pod 资源注入 + 视图 env 构建）
- [x] R2-2 实现 `myapp/utils/rdma.py`；`py_k8s.make_pod`/`create_debug_pod` 增 `resource_rdma=''`；
      `view_task.run_pod`、`view_notebook` 两处、`view_pipeline` 接线
- [x] R2-3 测试绿 + 回归 `myapp/tests/utils/test_py_k8s.py`、`test_get_gpu.py`
- [x] R2-4 commit：`feat(rdma): 单任务 debug/run 与 notebook pod 下发 RDMA env 与扩展资源`

### R3 Project_User.org 消费点

- [x] R3-1 测试先红：`myapp/tests/utils/test_resource_group.py` + `myapp/tests/migrations/test_migration_d6e7f8a9b0c1.py`
- [x] R3-2 实现 `myapp/utils/resource_group.py`；`Task.org`/`Notebook.org` 列 + Alembic 迁移；
      `get_node_selector` 交集合并；`view_task`/`view_notebook` 表单字段与 pre_add/pre_update 校验
- [x] R3-3 测试绿 + 迁移 up/down 验证 + 相关回归（dev 库版本戳校正后升级到 head）
- [x] R3-4 commit：`feat(perm): 成员可用资源组(Project_User.org)消费点——任务/Notebook 资源组过滤与校验`

### R4 文档刷新与裁决记档

- [x] R4-1 `docs/功能核查/03-缺口清单.md` 行级刷新（L27-2/L27-3/L65-6/L49-4/L28-1）
- [x] R4-2 `docs/功能核查/10-遗留问题处理记录.md` §3 核实结论；`docs/测试用例/缺陷与待授权清单.md` 备注刷新；`CLAUDE.md` 补同步脚本指引
- [x] R4-3 commit：`docs: 残留项补齐与裁决记档（overlay 同步/RDMA/资源组消费点）`

## 完成定义

四项各有「红→绿→commit」在库；`myapp/tests/{admin,utils,migrations}` 相关用例全绿；03/10/台账与代码状态一致。

---

### R5 RBAC 菜单可见性

- [x] R5-1 测试先红：`myapp/tests/views/test_home_menu_rbac.py`
- [x] R5-2 实现 `myapp/views/menu_access.py` + `home.py` 接线
- [x] R5-3 测试绿 + 回归 `test_home_menu.py`/`test_rbac.py`；commit

### R6 配额管理对象与界面

- [x] R6-1 测试先红：`myapp/tests/utils/test_quota_management.py` + `myapp/tests/migrations/test_migration_e7f8a9b0c1d2.py`
- [x] R6-2 实现 `model_quota.py`、`view_quota.py`、`resource_quota.py` 扩展、view_task/view_notebook 接线、home.py 菜单、迁移
- [x] R6-3 测试绿 + 回归 `test_resource_quota.py`/`test_max_task_gpu.py`；dev 库升级到 `e7f8a9b0c1d2`；commit

### R7 组织架构

- [x] R7-1 测试先红：`myapp/tests/utils/test_department.py` + `myapp/tests/migrations/test_migration_f8a9b0c1d2e3.py`
- [x] R7-2 实现 `model_department.py`、`view_department.py`、MyUser.department_id、用户视图表单、home.py 菜单、迁移
- [x] R7-3 测试绿 + 回归用户/角色相关测试；dev 库升级到 `f8a9b0c1d2e3`；commit

### R8 前端构建互斥

- [x] R8-1 测试先红：`tests/run_sh_test.sh` 新增锁用例
- [x] R8-2 实现 run.sh flock 互斥
- [x] R8-3 `bash tests/run_sh_test.sh` 全绿（89 passed）；commit
