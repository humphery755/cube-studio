# llm-benchmark

大模型推理性能压测算子（入口 `start.py`，平台任务模板 `llm-benchmark`）。

## 上游开源项目

- [huggingface/optimum-benchmark](https://github.com/huggingface/optimum-benchmark)（Apache-2.0）
- 入口：`optimum-benchmark --config-dir <dir> --config-name <name>`（Hydra 配置驱动）
- 选型理由：官方需求是「加载本地 HuggingFace 模型，按 batch/轮数/生成长度压测，
  输出吞吐、时延与 CPU/内存/GPU 显存消耗；4bit/8bit 用 bitsandbytes 加载」。
  optimum-benchmark 原生覆盖本地 HF 模型 + bitsandbytes 4bit/8bit + 时延/吞吐/内存追踪；
  vLLM 的 bitsandbytes 插件仅支持 in-flight 4bit，无法满足 8bit 选项。
- 平台侧只做参数 -> 配置映射与结果汇总，不实现压测引擎。

## 镜像与构建

- 镜像：`$HUBHOST/llm-benchmark:20270101`
- 构建：`bash job/llm-benchmark/build.sh`
- 工作目录：`/app`，命令：`python start.py`

## 启动参数（argparse 全集）

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `--model_path` | str | 空（必填） | 本地 HF 模型路径或名，多个逗号分隔，逐个 × 每种量化评测 |
| `--output_dir` | str | `/mnt/output` | 结果输出目录 |
| `--prompts_path` | str | 空 | txt/json/jsonl 测试集；不填走内置 4 条默认 prompt |
| `--quantization` | str | `none` | `none`/`4bit`/`8bit`，逗号多选；4bit/8bit 用 bitsandbytes 加载 |
| `--dtype` | str | `float16` | `auto`/`float16`/`bfloat16`/`float32` |
| `--batch_size` | int | `1` | 每轮请求数（input_shapes.batch_size） |
| `--iterations` | int | `20` | 正式评测轮数 |
| `--max_new_tokens` | int | `128` | 每条最大生成 token |
| `--input_length` | int | `512` | 输入 prompt token 长度 |
| `--device` | str | `cuda` | `cuda`/`cpu` |
| `--trust_remote_code` | bool | `true` | 是否信任模型远端代码 |

## 输出

- 每组合目录 `<output_dir>/<模型名>/<量化>/`：`summary.json`、`detail.csv`、
  `resource_samples.jsonl` 以及 optimum-benchmark 原始 `benchmark_report.json`
- 顶层：`summary.json` / `summary_zh.json`（嵌套 `{模型: {量化: 指标}}`）、
  单指标对比 CSV（`throughput_tokens.csv`、`throughput_requests.csv`、`latency.csv`、`memory.csv`）、
  `summary_metrics_detail.csv` 长表
- 指标：`tokens_per_second`（decode 吞吐）、`requests_per_second`、`latency_mean_s`/
  `p50`/`p95`/`p99`、`prefill_latency_mean_s`、`max_ram_mb`、`max_global_vram_mb`、
  `max_process_vram_mb`、`max_reserved_mb`、`max_allocated_mb`

## 说明

- optimum-benchmark 的推理场景使用固定 shape 的合成输入（`--input_length` / `--batch_size`），
  不消费 prompt 文本；`--prompts_path` 用于校验测试集并记录 prompt 数量，生成 token 数由
  `--max_new_tokens` 控制。

## 测试

```bash
cd job-template && PYTHONPATH=job/llm-benchmark ../.venv/bin/python -m unittest discover -s job/llm-benchmark/tests
```
