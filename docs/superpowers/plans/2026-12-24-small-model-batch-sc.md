# 小模型域 批次 S-C（S3 ray/nni 超参搜索）实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** 复活 hyperparameter-search-nni / hyperparameter-search-ray 两条种子为真实算子（NNI 实验 + Ray Tune ASHA），产出结果 CSV 与 `/metric.json` 平行坐标图（平台 S7 渲染）。
**Architecture:** 两算子全新目录；纯逻辑（配置生成/sqlite 汇总/命令拼装/产出结构）可单测，nnictl/tune.run 以 mock 测契约；无死参数。
**Tech Stack:** Python 3.11 宿主机单测（sqlite3 标准库）；nni/ray 镜像内运行。
**Spec:** `docs/superpowers/specs/2026-12-24-small-model-batch-sc-design.md`

## Global Constraints

- 反假成功：outfile 缺失/无 FINAL 指标/metric 键缺失 → 显式报错，禁空 CSV 或静默跳过。
- 不注册死参数（objective_goal/metric_name/additional_metric_names 剔除；algorithm_setting 接线 tuner.classArgs）。
- ray `--params` 受限 eval（globals 仅 tune，builtins 清空）。
- 单测跑法：`cd job-template && PYTHONPATH=job/hyperparameter-search-nni ../.venv/bin/python -m unittest discover -s job/hyperparameter-search-nni/tests`（ray 同理）。

## Review Focus

1. `--parameters` JSON 非法/空 → make_config 显式报错。
2. KFJ_TASK_RESOURCE_GPU 形态（`1`、`1(显存)`、空、0）→ trialGpuNumber 与 useActiveGpu 正确。
3. sqlite 库不存在/无 FINAL 指标 → 显式报错（不产出空 CSV）。
4. ray trial 并发写同一 outfile → 复制副本语义与 README 提示一致。
5. `/metric.json` 非法 JSON 风险（nan/inf）→ 写出前校验。

---

### Task 1: nni launcher.py（配置生成 + 启动 + 结果汇总）

**Files:** Create: `job-template/job/hyperparameter-search-nni/launcher.py`；Test: `.../tests/test_make_config.py`、`.../tests/test_collect.py`

**Interfaces:**
- Produces: `make_config(args, env)` → dict（searchSpace/trialConcurrency/trialCommand/trialCodeDirectory/maxExperimentDuration/maxTrialNumber/trialGpuNumber/tuner{name,classArgs}/trainingService{platform,useActiveGpu}）；`run_nni(config_path, port)`（nnictl create --config --foreground -p）；`collect_results(db_path, workdir, metric_path='/metric.json')` → 写 nni-result.csv + metric.json，返回行数；无 FINAL raise。

- [ ] Step 1: 失败测试：make_config 6 用例（searchSpace 转换、并发/最大 trial、时长 `{n}s`、GPU 括号解析 `1(显存)`→1/空→0、useActiveGpu 布尔、algorithm_setting JSON 合并进 classArgs 且非法 JSON 报错）；collect 3 用例（真 sqlite 临时库建 MetricData(type=FINAL)+TrialJobEvent 喂数据 → CSV 每 trial 一行末列 result + metric.json 为合法 JSON 含 parallel；无 FINAL → raise；库不存在 → raise）。
- [ ] Step 2: RED。
- [ ] Step 3: 实现 launcher.py（yaml 写 workdir/controll_template.yaml——无 pyyaml 依赖时用 JSON 兼容 YAML 子集写入；sqlite3 标准库汇总；metric.json 为 echart-parallel option）。
- [ ] Step 4: GREEN。
- [ ] Step 5: commit `feat: hyperparameter-search-nni 算子(配置生成+sqlite 汇总+metric.json, S3)`

### Task 2: nni 构建物与种子

**Files:** Create: `Dockerfile`、`build.sh`、`README.md`；Modify: `myapp/init/init-job-template.json`（hyperparameter-search-nni 条）

- [ ] Step 1: Dockerfile（python:3.9 + nni + pyyaml）+ build.sh（镜像 hyperparameter-search-nni:20261224）+ README（参数表 9 项、trial 上报约定、PORT1/metric.json 说明）。
- [ ] Step 2: 种子 force_update：image_name/gitpath/command `python3 launcher.py`/args 9 项 schema/describe。
- [ ] Step 3: commit `feat: hyperparameter-search-nni 镜像构建物与种子(S3)`

### Task 3: ray launcher.py（搜索空间 + trial 执行 + 产出）

**Files:** Create: `job-template/job/hyperparameter-search-ray/launcher.py`；Test: `.../tests/test_params.py`、`test_trial.py`、`test_outputs.py`

**Interfaces:**
- Produces: `parse_params(raw, tune)` → dict（受限 eval）；`build_trial_command(workdir, command, config)` → str；`run_trial(config, ctx)`（执行→outfile 校验→副本→读指标→tune.report）；`write_outputs(analysis, ctx)` → CSV + `_best.json` + `/metric.json`。

- [ ] Step 1: 失败测试：params 4 用例（grid_search/choice/uniform 解析、非法字符串报错、builtins 隔离 `__import__` 不可用）；trial 4 用例（命令拼装逐超参追加、outfile 缺失报错、副本命名 `_<params>.json`、metric 键缺失报错）；outputs 3 用例（CSV 含 config/* 与 metric 列、_best.json 结构、metric.json echart-parallel + file_path，tune.run mock）。
- [ ] Step 2: RED。
- [ ] Step 3: 实现（subprocess 执行 trial；ASHAScheduler；include_dashboard=False；metric.json 写出前 JSON 合法性校验）。
- [ ] Step 4: GREEN。
- [ ] Step 5: commit `feat: hyperparameter-search-ray 算子(Ray Tune+ASHA+trial 执行+三件产出, S3)`

### Task 4: ray 构建物与种子

**Files:** Create: `Dockerfile`、`build.sh`、`README.md`；Modify: 种子 hyperparameter-search-ray 条

- [ ] Step 1: Dockerfile（python:3.9 + ray[tune] + scikit-learn 示例依赖）+ build.sh（hyperparameter-search-ray:20261224）+ README（8 参数表、训练脚本约定、outfile 并发提示）。
- [ ] Step 2: 种子 force_update（command/args 8 项/describe）。
- [ ] Step 3: commit `feat: hyperparameter-search-ray 镜像构建物与种子(S3)`

### Task 5: 集成脚本 + 契约测试 + 全量回归

**Files:** Create: `tests/hyperparam_check.py`、`myapp/tests/admin/test_hyperparam_seeds.py`

- [ ] Step 1: 集成脚本：探测 nni/ray 可用性——不可用 SKIP 记档；可用则起最小实验（nni: 2 trial 假脚本；ray: 2 trial 假训练脚本）断言 CSV/metric.json。
- [ ] Step 2: 种子契约测试（两条 force_update/镜像 tag/参数名与 argparse 一致）。
- [ ] Step 3: 全量回归（S-C 单测 + 既有平台/算子套件）。
- [ ] Step 4: commit `feat: S-C 集成脚本与种子契约测试(S3)`
