# llama_factory

LLaMA-Factory SFT 微调算子（兼容历史模板名 `llama-factory`、`qwen2`、`chatglm4`；入口 `start.py`）。

> 目录名 `llama_factory` 对应遗留种子 `gitpath=/job-template/job/llama_factory`；
> 新模板（deepseek / llama-factory-sft/reward/ppo/eval）使用 `job-template/job/llama-factory`。

## 上游开源项目

- [hiyouga/LLaMA-Factory](https://github.com/hiyouga/LLaMA-Factory)（Apache-2.0）
- 入口：`llamafactory-cli train <config.json>`（等价 `python -m llamafactory.cli train`，
  上游对应 `src/train.py`）
- 平台脚本只做参数 -> JSON 配置映射，不实现训练算法。

## 镜像与构建

- 镜像：`$HUBHOST/llama_factory:20270101`
- 构建：`bash job/llama_factory/build.sh`
- 工作目录：`/root/llama_factory`，命令：`python start.py`

## 启动参数（argparse 全集，21 参数）

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `--stage` | str | `sft` | 训练阶段 |
| `--do_train` | bool | `true` | 是否训练 |
| `--model_name` | str | `deepseek-ai/DeepSeek-R1-Distill-Qwen-7B` | 模型名 |
| `--model_path` | str | 空 | 本地模型路径（配置后忽略 model_name） |
| `--dataset` | str | `identity` | 数据集名（逗号分隔） |
| `--template` | str | `deepseek3` | 对话模板（qwen2 用 `qwen`、chatglm4 用 `chatglm4` 等） |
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
| `--quantization_bit` | str | `none` | `4`/`8`/`none` |
| `--fp16` | bool | `true` | 混合精度 |
| `--merge_lora` | bool | `false` | 训练后合并 LoRA 导出 |

## 测试

```bash
cd job-template && PYTHONPATH=job/llama_factory ../.venv/bin/python -m unittest discover -s job/llama_factory/tests
```
