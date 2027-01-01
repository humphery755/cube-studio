# LLM-Pruner 大模型结构化剪枝算子镜像（入口 start.py）
# 上游：https://github.com/horseee/LLM-Pruner （MIT）
FROM pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

RUN git clone --depth 1 https://github.com/horseee/LLM-Pruner.git /opt/LLM-Pruner && \
    pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
        "transformers>=4.45.0" \
        "accelerate>=0.34.0" \
        "peft>=0.12.0" \
        "datasets>=2.16.0" \
        "sentencepiece>=0.2.0" \
        "scipy>=1.13.0" \
        "protobuf>=4.25.0"

COPY job/llm-prune/ /app/

WORKDIR /app
ENV PYTHONPATH=/app:${PYTHONPATH:-}
ENV LLM_PRUNER_DIR=/opt/LLM-Pruner
ENV PYTHONUNBUFFERED=1
