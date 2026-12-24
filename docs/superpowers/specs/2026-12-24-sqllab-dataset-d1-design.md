# D1 sqllab 结果电子表格视图 + 保存为数据集 设计

> 日期：2026-12-24。依据：`docs/功能核查/11-缺口需求设计/01-数据集.md` D1（已用户确认；「建模」收窄为结果分析、图表/透视记商业版占位）。

## 1. 意图

打通「查询结果 → 数据集」一跳：结果区新增电子表格视图（只读渲染）与「保存为数据集」动作，保存后 dataset 表登记、explore 可探索、数据集导入算子可消费（Phase 1 下游链路完备，仅缺这一跳）。

## 2. 目标 / 非目标 / 反目标

**目标**
- 后端 `POST /idex/save_dataset/<task_id>`：success 任务的结果 CSV 登记为 dataset 行（path 指向 `/static/global/sqllab/result/<qid>.csv` 的 dataset path 语义）。
- 前端 TaskList 结果区：①「表格/电子表格」视图切换（电子表格=分页+列排序+列宽拖拽+文本复制+导出 CSV，全只读）；②「保存为数据集」按钮（弹窗填名称/描述 → 调端点 → 成功提示）。

**非目标**：结果编辑/回写（无语义）；图表/透视/建模（商业版占位）；改既有默认紧凑表格视图。

**反目标**：非 success 任务保存出空数据集；静默失败（权限/状态/文件缺失显式报错）。

## 3. 约束与裁决（my calls）

- **Univer → antd Table 自实现**（偏离 D1 设计选型）：package.json 是前会话 i18n WIP（+4 依赖未提交），加 univer 会连带 WIP 入库违反纪律；Univer 的核心价值是编辑（本场景只读用不上）；antd Table + 手写列宽拖拽（onMouseDown ~40 行，零新依赖）覆盖全部验收能力且风格一致。WIP 落库后如需 Univer 可再评估。
- 前端改动面：`TaskList.tsx`（git 干净 ✓）；后端：`view_sqllab.py`（无 WIP ✓）+ Dataset 模型只读复用。
- 数据集 path 语义：`/static/global/sqllab/result/<qid>.csv`（explore 的 static 根解析 `/mnt/x → static/mnt/x` 同族——Phase 1 dataset_files 探索链直接可读）。

## 4. 实现设计

### 4.1 后端 save_dataset

- 权限：本人或 admin（对齐 stop 先例）；非 success → `{'err_msg': '仅查询成功的任务可保存为数据集'}`（业务校验）。
- 文件校验：`/data/k8s/kubeflow/global/sqllab/result/<qid>.csv` 不存在 → 显式 err_msg。
- 登记：`Dataset(name=<入参，默认 sqllab_<qid>>, label=<入参, describe='sqllab 查询结果: <sql 截断 100 字>', version='v1', path='/static/global/sqllab/result/<qid>.csv', source_type='sqllab', source='sqllab', created_by_fk=g.user.id)`；重名冲突（name 已存在）→ 显式 err_msg（不静默覆盖）。
- 返回 `{'err_msg': '', 'dataset_id': <id>, 'message': '已保存，可在数据集列表查看并探索'}`。

### 4.2 前端（TaskList.tsx）

- 结果工具栏（TableBox 上方）增：`表格/电子表格` Segmented 切换 + `保存为数据集` 按钮。
- 电子表格视图：antd Table（columns 由 result[0] 动态生成；sorter 每列；pagination 20/页 showSizeChanger；components.header.cell 手写 resize handle 拖宽；dataSource 全量）+ 顶部「导出 CSV」复用现有 download_url。
- 保存按钮：Modal（名称/描述输入，默认名 `sqllab_<task_id>`）→ POST → message 成功/失败（err_msg 显式展示）。

### 4.3 测试

- 后端单测（app_context + 真实库建 Sqllab_Query 行 + 写结果 CSV fixture + 清理）：success 保存登记字段/path 断言；非 success/权限/文件缺失/重名 err_msg；保存后 explore API（`/api/explore/<dataset_id>`）可读出 shape/head。
- 集成 `tests/sqllab_dataset_check.py`：真实 MySQL 查询→handle_task→save_dataset→dataset 行 + explore 真实读→清理（dataset 行 + 查询行）。
- 前端：`npx tsc --noEmit`（组件无 jest 基建记档——App.test.tsx 是 WIP）。

### 4.4 验收（D1 原文对齐）

① 电子表格渲染千行级结果并导出（分页 Table 千行 + 导出按钮）；② 保存后数据集列表可见、explore 可探索、数据集导入算子可消费（path 即 `/mnt` 族 dataset 语义，导入算子 `--src_type=当前平台` 读同一 static 根）；③ 全程无静默失败。

## 5. 遗留给计划

- Dataset 必填字段的最小集核对（pre_add 校验——实现时按 view_dataset 的 add_columns 定）。
- 手写列宽拖拽的事件细节（pointer capture、min width）。
