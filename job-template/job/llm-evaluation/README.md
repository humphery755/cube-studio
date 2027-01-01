# llm-evaluation

大模型自动评测与报告算子（入口 `start.py`，平台任务模板 `llm-evaluation`）。

## 上游开源项目

- [EleutherAI/lm-evaluation-harness](https://github.com/EleutherAI/lm-evaluation-harness)（MIT，`lm_eval` CLI）
- 入口：`python -m lm_eval --model hf|local-chat-completions --tasks ... --output_path ...`
- 平台侧只提供参数适配与报告汇总（`summary.json` / `report.md`），评测执行全部由上游完成。

## 镜像与构建

- 镜像：`$HUBHOST/llm-evaluation:20270101`
- 构建：`bash job/llm-evaluation/build.sh`
- 工作目录：`/app`，命令：`python start.py`

## 启动参数（argparse 全集）

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `--model_path` | str | 空 | 本地 HF 模型路径或模型名；endpoint 模式下用于 tokenizer |
| `--model_endpoint` | str | 空 | OpenAI 兼容服务地址（配置后走 `local-chat-completions`） |
| `--model_name` | str | 空 | endpoint 模式模型名（空则取 model_path 末段） |
| `--api_key` | str | 空 | endpoint API Key（写入 `OPENAI_API_KEY`） |
| `--eval_dataset` | str | `mmlu` | lm_eval 任务名，多个逗号分隔 |
| `--metrics` | str | 空 | 报告保留的指标前缀（如 `acc,pass@1`），空=全部 |
| `--output_dir` | str | `/mnt/output` | 结果输出目录（原始终端在 `raw/`，报告在根目录） |
| `--batch_size` | str | `auto` | 批大小（`auto` 或整数） |
| `--num_fewshot` | int | `0` | few-shot 示例数 |
| `--limit` | str | 空 | 每任务最大样本数 |
| `--max_new_tokens` | int | `1024` | 生成任务最大新 token（`--gen_kwargs`） |
| `--device` | str | `cuda:0` | hf 模式设备 |
| `--dtype` | str | `auto` | `auto`/`float16`/`bfloat16`/`float32` |
| `--trust_remote_code` | bool | `true` | 是否信任模型远端代码 |
| `--num_concurrent` | int | `1` | endpoint 模式并发请求数 |
| `--apply_chat_template` | bool | `false` | 对话模板评测 |

`--model_path` 与 `--model_endpoint` 至少配置一个，否则显式报错。

## 测试

```bash
cd job-template && PYTHONPATH=job/llm-evaluation ../.venv/bin/python -m unittest discover -s job/llm-evaluation/tests
```
