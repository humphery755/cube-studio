# opencompass

OpenCompass 大模型评测算子（入口 `start.py`，平台任务模板 `opencompass`）。

## 上游开源项目

- [open-compass/opencompass](https://github.com/open-compass/opencompass)（Apache-2.0）
- 入口：`opencompass --hf-path <model> --hf-type <chat|base> --datasets <names...> -w <work_dir>`
  （上游 run.py 的 HuggingFace 快捷参数，`start.py` 只负责拆分多模型/多数据集并顺序调用）

## 镜像与构建

- 镜像：`$HUBHOST/opencompass:20270101`
- 构建：`bash job/opencompass/build.sh`（需联网拉取 pytorch 基础镜像与 opencompass）
- 工作目录：`/app`，命令：`python start.py`

## 启动参数（argparse 全集）

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `--model_path` | str | 空（必填） | 模型名/本地路径，多个用英文（或中文）逗号分隔 |
| `--datasets` | str | `gsm8k` | 数据集配置名，多个逗号分隔（gsm8k/math/cmmlu/ceval/mmlu/humaneval/mbpp/triviaqa/drop/nq 及 `demo_showcase_*` 演示集） |
| `--hf_type` | str | `chat` | `chat`（对话/指令微调）/ `base`（基础因果 LM） |
| `--output_path` | str | `/mnt/{{creator}}/pipeline/example/export-result` | 评估结果与汇总输出目录；多模型时每个模型写入 `<output_path>/<模型名>/` |

## 说明

- `demo_showcase_*` 为 10 条本地样例演示集，仅用于冒烟验证流程，不代表真实评测结果。
- 评测数据若需离线，可通过环境变量 `HF_ENDPOINT` / `HF_DATASETS_OFFLINE` 控制（种子默认 `HF_ENDPOINT=https://hf-mirror.com`）。
- 无自定义评测算法，全部由 OpenCompass 上游 runner 执行。

## 测试

```bash
cd job-template && PYTHONPATH=job/opencompass ../.venv/bin/python -m unittest discover -s job/opencompass/tests
```
