# llm-prune

大模型结构化剪枝算子（入口 `start.py`，平台任务模板 `llm-prune`）。

## 上游开源项目

- [horseee/LLM-Pruner](https://github.com/horseee/LLM-Pruner)（MIT）
- 入口：`python /opt/LLM-Pruner/hf_prune.py --base_model ... --pruner_type taylor --block_wise ...`
- 支持 `random`/`l1`/`l2`/`taylor` 剪枝器、`block_wise`/`channel_wise`/`layer_wise` 三种模式；
  上游完成重要性评估、结构化剪枝与权重保存，本脚本只做参数映射（含 `--save_ckpt_log_name pruned_model`
  与 `--save_model`），并以 `--output_path` 作为运行工作目录（上游在 `log/` 下保存模型与日志）。

## 镜像与构建

- 镜像：`$HUBHOST/llm-prune:20270101`
- 构建：`bash job/llm-prune/build.sh`
- 工作目录：`/app`，命令：`python start.py`

## 启动参数（argparse 全集，对齐官方文档 llm-prune 节）

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `--base_model` | str | 空（必填） | 待剪枝模型路径 |
| `--output_path` | str | `/mnt/output` | 日志与模型输出目录（作为 cwd） |
| `--pruning_ratio` | float | `0.25` | 剪掉比例（0-1） |
| `--pruner_type` | str | `taylor` | `random`/`l1`/`l2`/`taylor` |
| `--prune_mode` | str | `block_wise` | `block_wise`/`channel_wise`/`layer_wise` |
| `--layer` | int | `12` | 仅 layer_wise：保留前 n 层 |
| `--block_attention_layer_start` | int | `4` | block_wise 注意力层起始 |
| `--block_attention_layer_end` | int | `11` | block_wise 注意力层结束 |
| `--block_mlp_layer_start` | int | `4` | block_wise MLP 层起始 |
| `--block_mlp_layer_end` | int | `11` | block_wise MLP 层结束 |
| `--iterative_steps` | int | `1` | 迭代剪枝步数（1-5） |
| `--global_pruning` | bool | `false` | 跨层统一比较 |
| `--grouping_strategy` | str | `sum` | `sum`/`mean`/`max`/`prod`/`first` |
| `--taylor` | str | `param_first` | `vectorize`/`param_second`/`param_first`/`param_mix` |
| `--num_examples` | int | `1` | 计算梯度样本数（1-20） |

## 测试

```bash
cd job-template && PYTHONPATH=job/llm-prune ../.venv/bin/python -m unittest discover -s job/llm-prune/tests
```
