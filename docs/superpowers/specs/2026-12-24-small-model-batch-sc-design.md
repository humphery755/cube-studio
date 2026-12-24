# 小模型域 批次 S-C（S3 超参搜索 ray/nni）设计

> 日期：2026-12-24。依据：`docs/功能核查/11-缺口需求设计/02-小模型.md` S3（已用户确认）。无人值守推进（用户「继续做」）。
> 前置已解锁：S4（pipeline 端口——NNI WebUI 消费 PORT1）、S7（metric echart 渲染——`/metric.json` 消费端）。
> 纪律：少改原始文件——两算子全新目录；种子 JSON 条目级 force_update。

## 1. 意图

复活两条「分布式后端规划中，当前单机」种子为真实算子：NNI（通用超参实验，trial 按 NNI 约定上报）+ Ray Tune（驱动外部训练命令多轮搜索，从评估 JSON 读指标），产出结果 CSV 与 `/metric.json` 平行坐标图（平台 S7 渲染）。

## 2. 目标 / 非目标 / 反目标

**目标**
- `job-template/job/hyperparameter-search-nni/`：launcher.py（make_config → nnictl create --foreground -p PORT1 → sqlite 汇总 CSV + `/metric.json`）+ Dockerfile/build.sh/README/tests + 种子 force_update。
- `job-template/job/hyperparameter-search-ray/`：launcher.py（tune.run + ASHA、trial 命令拼装、outfile 复制区分、CSV + `_best.json` + `/metric.json`）+ Dockerfile/build.sh/README/tests + 种子 force_update。

**非目标**：多节点分布式训练（两算子均 local platform）；NNI WebUI 的平台侧入口（S4 已给端口，WebUI 由 NNI 自带）。

**反目标**：保留死参数（官方 4 个预留参数自研必须剔除或接线）；outfile 缺失静默跳过；trial 无最终指标却产出空 CSV。

## 3. 约束与裁决（my calls）

- **官方死参数处置**（需求设计明许「剔除或接线」）：`algorithm_setting` **接线**进 `tuner.classArgs`（算法额外配置有真实语义）；`objective_goal` / `objective_metric_name` / `objective_additional_metric_names` **剔除**（NNI config 无对应字段，平台侧概念，不注册参数）。
- **ray `--params` 解析**：官方用 `eval()`（搜索空间含 `tune.grid_search(...)` 调用）。自研用**受限 eval**（globals 仅注入 `tune`，清空 `__builtins__`）——兼容官方字符串形态、降低任意代码面；非法字符串显式报错。
- **ray outfile 并发竞争**：保持官方语义（读后复制 `_<params>.json` 副本区分 trial）+ README 写明「训练脚本宜按超参生成唯一结果路径」。
- **NNI 结果汇总**：sqlite `/root/nni-experiments/_latest/db/nni.sqlite` 读 `MetricData`(type=FINAL) 与 `TrialJobEvent`——路径经 `--nni_db` 可覆盖（测试用临时库）；无 FINAL 指标显式报错（不产出空 CSV）。
- **`/metric.json` 形态**：echart-parallel option（`metric_type=echart-parallel` + `file_path` 指向 CSV + parallel 轴定义）——与 S7 渲染端（合法 JSON 即 echart）契约一致。
- **单测层**：宿主机无 nni/ray——make_config（yaml 结构）、sqlite 汇总（真 sqlite3 临时库）、trial 命令拼装、outfile 复制、`/metric.json` 结构等纯逻辑单测；nnictl/tune.run 以 mock 测调用契约；真跑留镜像档。

## 4. 实现设计

### 4.1 hyperparameter-search-nni/launcher.py

- 参数：`--workdir --command --parameters --parallel_trial_count --max_trial_count --max_exec_duration --objective_type --algorithm_name --algorithm_setting --nni_db`（9 项，无死参数）。
- `make_config(args, env)` → dict（写 `workdir/controll_template.yaml`）：searchSpace（JSON→YAML，_type/_value 原样）、trialConcurrency、trialCommand、trialCodeDirectory=workdir、maxExperimentDuration=`{max_exec_duration}s`、maxTrialNumber、trialGpuNumber（`KFJ_TASK_RESOURCE_GPU` 含 `(` 取括号前数字，缺省 0）、tuner.name/classArgs（optimize_mode=objective_type + algorithm_setting JSON 合并）、trainingService（platform=local、useActiveGpu=gpu>0）。
- `run_nni(config_path)`：`nnictl create --config <yaml> --foreground -p {PORT1|80}`（subprocess，显式失败）。
- `collect_results(db_path, workdir)`：sqlite 读 FINAL MetricData + TrialJobEvent → 每 trial 参数+指标行 → `workdir/nni-result.csv`（末列 `result`）+ `/metric.json`（parallel option）；无 FINAL 显式报错。

### 4.2 hyperparameter-search-ray/launcher.py

- 参数：`--workdir --command --params --outfile --metric --mode --num_samples --result_save_path`（8 项照官方）。
- `parse_params(raw)`：受限 eval（globals={'tune': ray.tune}）→ 搜索空间 dict；非法显式报错。
- `build_trial_command(workdir, command, config)`：`cd {workdir} && {command}` + 逐超参 `--{key} {value}`。
- `train_model(config)`：执行命令（subprocess）→ outfile 缺失报错 → 复制 `_<params_json>.json` 副本 → 读 JSON → `tune.report({metric: result[metric]})`（metric 键缺失报错）。
- `run_search(...)`：`tune.run(train_model, config=params, metric=metric, mode=mode, num_samples=..., scheduler=ASHAScheduler(), include_dashboard=False)`。
- 产出：`result_save_path` CSV（config/* 列 + metric 列）、`<名>_best.json`（最佳配置）、`/metric.json`（echart-parallel + file_path）。

### 4.3 测试

- nni：`tests/test_make_config.py`（yaml 结构 6 用例：searchSpace/并发/GPU 括号解析/useActiveGpu/时长/algorithm_setting 合并）、`tests/test_collect.py`（真 sqlite 临时库喂 MetricData+TrialJobEvent → CSV 行与 metric.json 结构；无 FINAL 报错）。
- ray：`tests/test_trial.py`（命令拼装/副本命名/metric 缺失报错/outfile 缺失报错）、`tests/test_params.py`（受限 eval 解析 grid_search/choice/uniform；非法字符串报错；builtins 隔离）、`tests/test_outputs.py`（CSV/_best.json/metric.json 结构，tune.run mock）。
- 集成：`tests/hyperparam_check.py`（本地真跑需 nni/ray——探测后 SKIP 记档，镜像/装依赖后复跑）。

## 5. 验收（对齐需求设计原文）

- 两算子种子 force_update 指向真实算子（镜像名对齐 build.sh）；
- NNI：make_config 契约单测 + sqlite 汇总单测 + PORT1/metric.json 产出形态；
- Ray：trial 命令拼装/副本区分/指标上报契约 + 三件产出结构；
- 全链（nnictl/tune.run 真跑）待镜像构建授权后验证。

## 6. 遗留给计划

- 镜像构建（需用户授权拉取基础镜像与 PyPI 源）——build.sh 就位。
- 真跑集成（nni/ray 环境）——与 S-B 同批授权后处理。
