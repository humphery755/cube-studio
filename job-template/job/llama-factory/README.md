# llama-factory

LLaMA-Factory 大模型训练/评估算子族（4 个运行文件共用一镜像，平台任务模板 `deepseek`、
`llama-factory-sft`、`llama-factory-reward`、`llama-factory-ppo`、`llama-factory-eval`）。

## 上游开源项目

- [hiyouga/LLaMA-Factory](https://github.com/hiyouga/LLaMA-Factory)（Apache-2.0）
- 入口：`llamafactory-cli train/eval/export <config.json>`（等价 `python -m llamafactory.cli <cmd>`，
  上游对应 `src/train.py` / `src/export_model.py`）
- 平台脚本只做表单参数 -> LLaMA-Factory JSON 配置映射（stage/do_train/model_name_or_path/
  dataset/template/finetuning_type/...），不实现训练算法。

## 子模板与运行文件

| 平台任务模板 | 运行文件 | `--stage` | 用途 |
| --- | --- | --- | --- |
| `deepseek` / `llama-factory-sft` | `start.py` | `sft` | 监督微调 SFT |
| `llama-factory-reward` | `start-reward.py` | `rm` | 奖励模型训练（`--dataset` 默认 `dpo_zh_demo`） |
| `llama-factory-ppo` | `start-ppo.py` | `ppo` | PPO 强化学习（额外 `--model_rm_lora_path`） |
| `llama-factory-eval` | `start-eval.py` | — | 模型评估（`--task` 默认 `cmmlu_test`） |

## 镜像与构建

- 镜像：`$HUBHOST/llama-factory:20270101`
- 构建：`bash job/llama-factory/build.sh`（需联网拉取 pytorch 基础镜像与 LLaMA-Factory 上游仓库）
- 工作目录：`/root/llama_factory`（上游仓库克隆到该目录，算子脚本叠加在仓库根）
- 命令：`python start.py` / `python start-reward.py` / `python start-ppo.py` / `python start-eval.py`

## 启动参数（argparse 全集）

### 训练脚本 `start.py` / `start-reward.py`（21 参数）

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `--stage` | str | `sft` / `rm` | 训练阶段 |
| `--do_train` | bool | `true` | 是否训练 |
| `--model_name` | str | `deepseek-ai/DeepSeek-R1-Distill-Qwen-7B` | 模型名（未传 model_path 时使用） |
| `--model_path` | str | 空 | 本地模型路径（配置后忽略 model_name） |
| `--dataset` | str | `identity` / `dpo_zh_demo` | 数据集名（逗号分隔） |
| `--template` | str | `deepseek3` | 对话模板 |
| `--finetuning_type` | str | `lora` | `full`/`freeze`/`lora` |
| `--lora_target` | str | `all` | LoRA 目标模块 |
| `--output_dir` | str | `/mnt/output` | 输出目录 |
| `--per_device_train_batch_size` | int | `4` | 每卡批大小 |
| `--gradient_accumulation_steps` | int | `4` | 梯度累积 |
| `--lr_scheduler_type` | str | `cosine` | 学习率调度 |
| `--logging_steps` | int | `10` | 日志步数 |
| `--save_steps` | int | `100` | 保存步数 |
| `--learning_rate` | float | `5e-5` | 学习率 |
| `--num_train_epochs` | float | `3` | 训练轮数 |
| `--max_samples` | int | `300` | 最大样本数（<=0 不限制） |
| `--max_grad_norm` | float | `1.0` | 梯度裁剪 |
| `--quantization_bit` | str | `none` | `4`/`8`/`none`（QLoRA） |
| `--fp16` | bool | `true` | 混合精度 |
| `--merge_lora` | bool | `false` | 训练后合并 LoRA 导出（`<output_dir>_merged`） |

### `start-ppo.py`（22 参数）

在训练脚本参数基础上新增：

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `--model_rm_lora_path` | str | 空 | reward 模型 LoRA 路径 -> 映射 `reward_model_adapters`（`reward_model` 取 `--model_path`/`--model_name`，`reward_model_type=lora`） |

### 评估脚本 `start-eval.py`（9 参数）

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `--model_path` | str | 空（必填） | 模型路径或 HF 名 |
| `--adapter_model_path` | str | 空 | LoRA 适配器路径 -> `adapter_name_or_path` |
| `--finetuning_type` | str | `lora` | `full`/`freeze`/`lora` |
| `--task` | str | `cmmlu_test` | 评估任务 |
| `--template` | str | `fewshot` | 对话模板 |
| `--lang` | str | `zh` | `en`/`zh` |
| `--n_shot` | int | `5` | few-shot 示例数 |
| `--output_dir` | str | `/mnt/output` | 结果输出目录（映射 `save_dir`） |
| `--batch_size` | int | `4` | 评估批大小 |

## 测试

```bash
cd job-template && PYTHONPATH=job/llama-factory ../.venv/bin/python -m unittest discover -s job/llama-factory/tests
```
