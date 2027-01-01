# model-quantization

模型量化算子（入口 `launcher.py`，平台任务模板 `model-quantization`，项目组 `模型处理`）。

## 上游开源项目（`--method` 分发）

| `--method` | 上游 OSS | 许可证 | 调用 |
| --- | --- | --- | --- |
| `gptq` | [ModelCloud/GPTQModel](https://github.com/ModelCloud/GPTQModel) | Apache-2.0 | `GPTQConfig` + `Quantize`（兼容旧版 `GPTQModel.load`） |
| `rtn` | [vllm-project/llm-compressor](https://github.com/vllm-project/llm-compressor) | Apache-2.0 | `QuantizationModifier` W4A16/W8A16 |
| `awq` | [casper-hansen/AutoAWQ](https://github.com/casper-hansen/AutoAWQ) | MIT | `AutoAWQForCausalLM.quantize()`（仅 4bit） |
| `fp8` | [vllm-project/llm-compressor](https://github.com/vllm-project/llm-compressor) | Apache-2.0 | `QuantizationModifier` FP8 |
| `int8` | [vllm-project/llm-compressor](https://github.com/vllm-project/llm-compressor) | Apache-2.0 | `QuantizationModifier` W8A8 |
| `gguf` | [ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp) | MIT | `convert_hf_to_gguf.py --outtype` |

## 镜像与构建

- 镜像：`$HUBHOST/model-quantization:20270101`
- 构建：`bash job/model-quantization/build.sh`
- 工作目录：`/app`，命令：`python3 launcher.py`

## 启动参数（argparse 全集）

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `--model_path` | str | 空（必填） | 待量化模型路径 |
| `--output_dir` | str | `/mnt/output` | 量化模型输出目录 |
| `--method` | str | `gptq` | `gptq`/`rtn`/`awq`/`fp8`/`int8`/`gguf` |
| `--bits` | str | `4` | `2`/`3`/`4`/`8`（按方法约束） |
| `--group_size` | int | `128` | GPTQ/AWQ 分组大小 |
| `--dataset` | str | `wikitext` | 校准语料：`wikitext` 或本地 txt/jsonl 路径 |
| `--num_samples` | int | `128` | 校准样本数 |
| `--seq_len` | int | `2048` | 校准序列长度 |
| `--trust_remote_code` | bool | `true` | 是否信任模型远端代码 |
| `--gguf_outtype` | str | `q4_K_M` | GGUF 输出类型 |
| `--device` | str | `cuda` | 模型所在设备 |

## 测试

```bash
cd job-template && PYTHONPATH=job/model-quantization ../.venv/bin/python -m unittest discover -s job/model-quantization/tests
```
