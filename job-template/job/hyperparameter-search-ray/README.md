# hyperparameter-search-ray（基于 Ray Tune + ASHA）

驱动外部训练命令做多轮超参搜索，从训练脚本写出的评估 JSON 读指标。

## 流程

1. `parse_params`：AST 白名单解析 `--params` 搜索空间（`tune.grid_search/choice/uniform/loguniform/randint/quniform/...`）——不使用 eval。
2. 每个 trial：`build_trial_argv`（命令 shlex.split + 逐超参 `--key value`）→ `subprocess.run(argv, cwd=workdir, shell=False)` → outfile 校验 → 复制 `_<params>.json` 副本区分 trial → `tune.report({metric: ...})`。
3. `tune.run(..., scheduler=ASHAScheduler(), include_dashboard=False)`。
4. 产出：`result_save_path` CSV（config/* 列 + metric 列）、`<名>_best.json`、`/metric.json`（echart-parallel，平台 S7 渲染）。

## 参数

| 参数 | 必填 | 说明 |
| --- | --- | --- |
| `--workdir` | 否 | 命令执行目录（相对 outfile/result_save_path 基于它解析） |
| `--command` | 否 | 训练命令（**纯 argv 形态**，不含 `&&`/管道等 shell 语法）；其后追加各超参 |
| `--params` | 否 | Ray Tune 搜索空间字典字符串 |
| `--outfile` | 是 | 训练脚本写出的评估结果 JSON 路径 |
| `--metric` | 否 | 评估指标名（在 outfile JSON 中读该 key，缺失显式报错） |
| `--mode` | 否 | max / min |
| `--num_samples` | 否 | 采样 trial 次数（grid_search 时通常 1） |
| `--result_save_path` | 否 | 结果 CSV 保存路径 |

## 训练脚本约定

- 接受被搜索的每个超参作为独立 CLI 参数（`--max_depth` 等）。
- 把评估指标写入 `--outfile` 指定的 JSON（键名与 `--metric` 一致）。
- 多 trial 并发写同一 outfile 有竞争——训练脚本宜按超参生成唯一结果路径（launcher 读后复制副本仅作区分，不消除写入竞争）。

## 测试

```bash
cd job-template && PYTHONPATH=job/hyperparameter-search-ray ../.venv/bin/python -m unittest discover -s job/hyperparameter-search-ray/tests
```
