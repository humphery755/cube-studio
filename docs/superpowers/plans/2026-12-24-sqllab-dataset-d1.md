# D1 sqllab 结果→数据集实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** sqllab 结果区电子表格视图（antd Table 零新依赖）+「保存为数据集」端点与按钮，打通结果→数据集→explore/导入消费闭环。
**Architecture:** 后端 view_sqllab 增 `POST /idex/save_dataset/<task_id>`（权限/状态/文件三重校验 + Dataset 登记）；前端 TaskList.tsx 结果区增视图切换（Segmented）+ 电子表格 Table（分页/排序/手写列宽拖拽）+ 保存 Modal。
**Tech Stack:** Flask/FAB + SQLA 1.4；React 17 + antd 4（零新依赖）。
**Spec:** `docs/superpowers/specs/2026-12-24-sqllab-dataset-d1-design.md`

## Global Constraints

- 前端不碰 package.json/lock（i18n WIP）——零新依赖；TaskList.tsx 干净可改。
- 数据集 path：`/static/global/sqllab/result/<qid>.csv`（dataset static 语义）。
- 错误语义：非 success/权限/文件缺失/重名 → 显式 err_msg（不静默）。
- 测试：后端 `bash -c 'set -a; source .env.local; set +a; .venv/bin/python -m unittest discover -s myapp/tests/views -p test_sqllab_save_dataset.py'`；集成 `bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/sqllab_dataset_check.py'`；前端 `cd myapp/frontend && npx tsc --noEmit -p tsconfig.json`。

## Review Focus

1. **非 success 任务保存出空数据集** → 状态校验用例。
2. **重名静默覆盖** → 重名 err_msg 用例。
3. **保存后 explore 读不到**（path 语义错） → 集成断言 explore shape/head。
4. **千行渲染卡死** → 分页 20/页 + dataSource 全量（antd Table 分页天然分段渲染）。
5. **权限绕过**（他人任务保存）→ 权限用例。

---

### Task 1: 后端 save_dataset 端点 + 单测

**Files:**
- Modify: `myapp/views/view_sqllab.py`（增端点 ~45 行）
- Test: `myapp/tests/views/test_sqllab_save_dataset.py`（新）

**Interfaces:**
- Produces: `POST /idex/save_dataset/<task_id>`（body `{name?, label?, describe?}`）→ `{'err_msg': '', 'dataset_id': int, 'message': str}` 或 `{'err_msg': '<业务文案>'}`；SystemExit 级错误（文件 IO 系统错误）上抛。

- [ ] Step 1: 失败测试（app_context + 真实库）：success 任务 + CSV fixture → 登记断言（name/path/source_type/describe 含 sql 截断）+ explore 可读；非 success → err_msg；无文件 → err_msg；重名 → err_msg；陌生人 → no permission；不存在 → raise。teardown 清理 dataset + query 行。
- [ ] Step 2: RED（端点不存在）
- [ ] Step 3: 实现（`from myapp.models.model_dataset import Dataset`；`pre_add` 不走 view 链——直接 ORM 建行；name 默认 `sqllab_<task_id>`；describe=`sqllab 查询结果: <qsql[:100]>`；created_by_fk=g.user.id）
- [ ] Step 4: GREEN + sqllab kill/query_exec 回归
- [ ] Step 5: commit `feat: sqllab 结果保存为数据集端点(D1)`

### Task 2: 前端结果区视图切换 + 保存按钮

**Files:**
- Modify: `myapp/frontend/src/pages/DataSearch/TaskList.tsx`（结果渲染区）

- [ ] Step 1: 实现——工具栏 Segmented（表格/电子表格）+ 保存 Modal（Form：名称/描述，默认 `sqllab_<task_id>`；POST `/idex/save_dataset/<id>`；成功 message + err_msg 显式 error）；电子表格视图：antd Table（columns=result[0] 映射 + 每列 sorter + ellipsis；pagination {pageSize:20, showSizeChanger}；components.header.cell 手写 resize：onMouseDown→document mousemove/up 计算 delta 设 column width state，min 60px）+ 「导出 CSV」按钮复用现有 download 逻辑。
- [ ] Step 2: `npx tsc --noEmit` 过。
- [ ] Step 3: commit `feat: sqllab 结果电子表格视图与保存为数据集按钮(D1)`

### Task 3: 集成验收 + 回归

**Files:** Create: `tests/sqllab_dataset_check.py`

- [ ] Step 1: 场景：真实 MySQL 查询（handle_task 同步）→ save_dataset（登录态）→ dataset 表行断言 → `GET /dataset_modelview/api/explore/<dataset_id>` shape/head 断言 → 数据集导入算子消费面（path 语义断言：`/static/global/sqllab/result/<qid>.csv` 存在于 static 根映射目录）→ 清理。
- [ ] Step 2: 跑通。
- [ ] Step 3: 全量回归（本计划 + 批次 A/D9/D8 全部套件与集成脚本）。
- [ ] Step 4: commit `feat: sqllab 保存为数据集真实集成验收(D1)`
