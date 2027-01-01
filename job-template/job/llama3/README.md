# llama3

Llama3 LoRA 微调算子（入口 `start.py`，平台任务模板 `llama3`）。

## 上游开源项目

- [pytorch/torchtune](https://github.com/pytorch/torchtune)（BSD-3-Clause，Meta 官方 Llama 微调库）
- 入口：`tune run lora_finetune_single_device --config llama3/8B_lora_single_device <overrides>`
  （`start.py` 负责把平台参数翻译为 torchtune 配置覆盖项，不实现训练算法）

## 镜像与构建

- 镜像：`$HUBHOST/llama3:20270101`（默认 `ccr.ccs.tencentyun.com/cube-studio/llama3:20270101`）
- 构建：`bash job/llama3/build.sh`（需联网拉取 pytorch 基础镜像与 torchtune）
- 工作目录：`/app`，命令：`python start.py`
- 支持 recipe：`lora_finetune_single_device` / `lora_finetune_distributed` / `full_finetune_single_device`

## 启动参数（argparse 全集）

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `--recipe` | str | `lora_finetune_single_device` | torchtune recipe |
| `--config_name` | str | 空（按 recipe 取 llama3 默认配置） | torchtune 内置配置名 |
| `--checkpoint_dir` | str | 空（必填） | Llama3 权重目录（映射 `checkpointer.checkpoint_dir`） |
| `--tokenizer_path` | str | 空（必填） | `tokenizer.model` 路径（映射 `tokenizer.path`） |
| `--output_dir` | str | `/mnt/output` | 输出目录 |
| `--dataset_source` | str | 空 | 训练数据路径（映射 `dataset.source`） |
| `--dataset_split` | str | `train` | 数据集 split |
| `--dataset_conversation_column` | str | `messages` | 对话列名 |
| `--epochs` | int | `1` | 训练轮数 |
| `--batch_size` | int | `2` | 每卡批大小 |
| `--gradient_accumulation_steps` | int | `1` | 梯度累积 |
| `--learning_rate` | float | `2e-4` | 学习率（映射 `optimizer.lr`） |
| `--max_steps` | int | `0` | 最大步数（0 不限制） |
| `--lora_rank` | int | `8` | LoRA rank（lora recipe 生效） |
| `--lora_alpha` | int | `16` | LoRA alpha（lora recipe 生效） |
| `--save_every_n_epochs` | int | `1` | 每 N epoch 保存 |
| `--seed` | int | `42` | 随机种子 |
| `--device` | str | `cuda` | `cuda` / `cpu` |

## 测试

```bash
cd job-template && PYTHONPATH=job/llama3 ../.venv/bin/python -m unittest discover -s job/llama3/tests
```
