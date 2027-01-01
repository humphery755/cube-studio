# model-distillation

模型蒸馏算子（入口 `launcher.py`，平台任务模板 `model-distillation`，项目组 `模型处理`）。

## 上游开源项目

- [huggingface/trl](https://github.com/huggingface/trl)（Apache-2.0）：`GKDTrainer`（分布蒸馏）/ `SFTTrainer`（数据集微调）
- transformers + peft（Apache-2.0，模型加载与 LoRA）

## 镜像与构建

- 镜像：`$HUBHOST/model-distillation:20270101`
- 构建：`bash job/model-distillation/build.sh`
- 工作目录：`/app`，命令：`python3 launcher.py`

## 启动参数（argparse 全集）

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `--teacher_model` | str | 空（kd 模式必填） | 教师模型路径 |
| `--student_model` | str | 空（必填） | 学生模型路径 |
| `--output_dir` | str | `/mnt/output` | 输出目录 |
| `--method` | str | `kd` | `kd`（GKDTrainer 分布蒸馏）/ `sft`（SFTTrainer 数据集微调） |
| `--dataset` | str | 空（必填） | 训练数据集（jsonl：prompt/response 或 text；txt 每行一条） |
| `--max_length` | int | `1024` | 最大序列长度 |
| `--epochs` | int | `3` | 训练轮数 |
| `--learning_rate` | float | `5e-5` | 学习率 |
| `--batch_size` | int | `1` | 每卡批大小 |
| `--gradient_accumulation_steps` | int | `4` | 梯度累积 |
| `--temperature` | float | `2.0` | 蒸馏温度（TRL `temperature`） |
| `--alpha` | float | `0.5` | KD 与 CE 混合权重（TRL `lmbda`） |
| `--lora_rank` | int | `8` | LoRA rank |
| `--lora_alpha` | int | `16` | LoRA alpha |
| `--merge_lora` | bool | `false` | 训练后合并 LoRA 权重 |

## 测试

```bash
cd job-template && PYTHONPATH=job/model-distillation ../.venv/bin/python -m unittest discover -s job/model-distillation/tests
```
