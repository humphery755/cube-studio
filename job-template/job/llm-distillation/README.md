# llm-distillation

硬标签知识蒸馏 / 知识蒸馏算子（入口 `start.py`，平台任务模板 `llm-distillation`）。

## 上游开源项目

- [huggingface/trl](https://github.com/huggingface/trl)（Apache-2.0）：
  - `SFTTrainer`（硬标签蒸馏的数据微调）
  - `GKDTrainer` / `GKDConfig`（teacher/student 概率分布知识蒸馏，`--lambda_kd` / `--tau`）
- transformers + peft（Apache-2.0，模型加载与 LoRA）
- 平台侧只做参数适配、教师生成数据组装、词数过滤与 Trainer 调用，不实现蒸馏损失算法。

## 镜像与构建

- 镜像：`$HUBHOST/llm-distillation:20270101`
- 构建：`bash job/llm-distillation/build.sh`
- 工作目录：`/app`，命令：`python start.py`

## 启动参数（argparse 全集，对齐官方文档 llm-distillation 节）

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `--type` | str | `HardDistillation` | `HardDistillation`（数据蒸馏）/ `KnowledgeDistillation`（知识蒸馏，显存要求高） |
| `--teacher_model_path_or_name` | str | 空（必填） | 教师模型 HF 名或本地路径 |
| `--student_model_path_or_name` | str | 空（必填） | 学生模型 HF 名或本地路径 |
| `--student_template` | str | 空 | 学生模型对话模板（如 qwen、deepseek） |
| `--out_model_path` | str | `/mnt/output` | 输出目录（LoRA 或合并后权重） |
| `--default_prompts_file_name` | str | `/app/default_prompts.txt` | 硬标签蒸馏提示词文件（txt 按行 / jsonl） |
| `--epochs` | int | `10` | 训练轮数 |
| `--num` | int | `30` | 数据生成/采样条数 |
| `--max_new_tokens` | int | `2048` | 教师生成最大 token |
| `--temperature` | float | `0.7` | 教师生成采样温度 |
| `--top_p` | float | `0.95` | 教师生成 top_p |
| `--seed` | int | `42` | 随机种子 |
| `--min_words` | int | `16` | 样本最少词数（CJK 逐字 + 英文按词） |
| `--max_words` | int | `4096` | 样本最多词数 |
| `--data_path` | str | `/app/distillation.jsonl` | [知识蒸馏] 数据集路径（jsonl，含 prompt/response） |
| `--lambda_kd` | float | `0.5` | KD 与 CE 混合权重（TRL `lmbda`） |
| `--tau` | float | `2.0` | 蒸馏温度（TRL `temperature`） |
| `--merge_lora` | bool | `false` | 训练后合并 LoRA 权重 |

`HardDistillation` 生成的过滤后数据集写入 `<out_model_path>/distilled_data.jsonl`。

## 测试

```bash
cd job-template && PYTHONPATH=job/llm-distillation ../.venv/bin/python -m unittest discover -s job/llm-distillation/tests
```
