# llm-quantization

大模型量化算子（入口 `start.py`，平台任务模板 `llm-quantization`）。

## 上游开源项目（`--job` 分发）

| `--job` | 上游 OSS | 许可证 | 入口/调用 |
| --- | --- | --- | --- |
| `gptq` | [ModelCloud/GPTQModel](https://github.com/ModelCloud/GPTQModel) | Apache-2.0 | Python API `GPTQConfig` + `Quantize`（旧版兼容 `GPTQModel.load`） |
| `awq` | [casper-hansen/AutoAWQ](https://github.com/casper-hansen/AutoAWQ) | MIT | `AutoAWQForCausalLM.from_pretrained().quantize()` |
| `gguf` | [ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp) | MIT | `convert_hf_to_gguf.py --outtype <q3_K_M...q8_0>` |
| `hf_quantize` | [vllm-project/llm-compressor](https://github.com/vllm-project/llm-compressor) | Apache-2.0 | `oneshot()` + `GPTQModifier`(W4A16) / `QuantizationModifier`(W8A8) |

本脚本只做参数校验、校准语料加载与引擎调度，不实现量化算法。

## 镜像与构建

- 镜像：`$HUBHOST/llm-quantization:20270101`
- 构建：`bash job/llm-quantization/build.sh`（需联网拉取 pytorch 基础镜像、llama.cpp 与各量化库）
- 工作目录：`/app`，命令：`python start.py`

## 启动参数（argparse 全集）

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `--job` | str | `hf_quantize` | `gptq` / `awq` / `gguf` / `hf_quantize` |
| `--model_path` | str | 空（必填） | 待量化模型路径 |
| `--quantization` | str | `4bit` | 量化位数/GGUF 类型：`2`/`3`/`4`/`8`/`4bit`/`8bit`/`q3_K_M`/`q3_K_L`/`q4_K_S`/`q4_K_M`/`q5_K_M`/`q8_0` |
| `--output_dir` | str | `/mnt/output` | 量化后模型导出目录 |
| `--group_size` | int | `128` | GPTQ/AWQ 分组大小 |
| `--num_samples` | int | `128` | 校准样本数 |
| `--trust_remote_code` | bool | `true` | 是否信任模型远端代码 |

约束（显式报错，不静默降级）：
- `awq` 仅支持 4bit；
- `hf_quantize` 仅支持 4bit(W4A16) / 8bit(W8A8)；
- `gguf` 的 `--quantization` 必须是 GGUF outtype 之一。

校准语料默认使用 `wikitext-2-raw-v1`，在线拉取失败时退回内置中文校准样本（日志 WARNING）。

## 测试

```bash
cd job-template && PYTHONPATH=job/llm-quantization ../.venv/bin/python -m unittest discover -s job/llm-quantization/tests
```
