# hyperparameter-search-nni（基于 NNI 的超参搜索）

通用超参实验：trial 脚本按 NNI 约定接收超参并上报最终指标（FINAL）。

## 流程

1. `make_config` 拼 `controll_template.yaml`（searchSpace/并发/时长/GPU/tuner/trainingService）。
2. `nnictl create --config <yaml> --foreground -p {PORT1|80}` 前台运行直至结束（平台 S4 注入 PORT1，WebUI 可达）。
3. `collect_results` 从 NNI sqlite 汇总 → `workdir/nni-result.csv`（每 trial 一行，末列 `result`）+ `/metric.json`（echart-parallel，平台 S7 渲染）。

## 参数

| 参数 | 说明 | 默认 |
| --- | --- | --- |
| `--workdir` | 代码/工作目录（trialCodeDirectory，CSV 也写此） | 必填 |
| `--command` | 每个 trial 的启动命令 | 必填 |
| `--parameters` | NNI 搜索空间 JSON | 必填 |
| `--parallel_trial_count` | 并行 trial 数 | 3 |
| `--max_trial_count` | 最大 trial 数 | 12 |
| `--max_exec_duration` | 最大实验时长（秒） | 86400 |
| `--objective_type` | maximize / minimize | maximize |
| `--algorithm_name` | 搜索算法（TPE/Random/Anneal/Evolution 等） | Random |
| `--algorithm_setting` | 算法额外配置 JSON（并入 tuner.classArgs） | 空 |
| `--nni_db` | NNI sqlite 结果库路径 | `/root/nni-experiments/_latest/db/nni.sqlite` |

官方预留死参数 `objective_goal` / `objective_metric_name` / `objective_additional_metric_names` 未注册（NNI config 无对应字段）。

## trial 脚本约定

NNI 在 workdir 下执行 `--command`；脚本需接收当次超参并**上报最终指标（FINAL）**，否则汇总显式报错（不产出空 CSV）。

## 测试

```bash
cd job-template && PYTHONPATH=job/hyperparameter-search-nni ../.venv/bin/python -m unittest discover -s job/hyperparameter-search-nni/tests
```
