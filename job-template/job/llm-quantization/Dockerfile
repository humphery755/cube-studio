# 大模型量化算子镜像（入口 start.py；gptq/awq/gguf/hf_quantize 四后端）
# 上游：GPTQModel（Apache-2.0）、AutoAWQ（MIT）、llama.cpp（MIT）、llm-compressor（Apache-2.0）
FROM pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

RUN git clone --depth 1 https://github.com/ggml-org/llama.cpp.git /opt/llama.cpp && \
    pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
        "gptqmodel>=4.0.0" \
        "autoawq>=0.2.7" \
        "llmcompressor>=0.5.0" \
        "datasets>=2.16.0" \
        "transformers>=4.45.0" \
        "accelerate>=0.34.0" \
        "sentencepiece>=0.2.0" \
        "protobuf>=4.25.0" \
        "gguf>=0.10.0"

COPY job/llm-quantization/ /app/

WORKDIR /app
ENV PYTHONPATH=/app:${PYTHONPATH:-}
ENV LLAMA_CPP_DIR=/opt/llama.cpp
ENV PYTHONUNBUFFERED=1
