# 硬标签蒸馏 / 知识蒸馏算子镜像（入口 start.py）
# 上游：https://github.com/huggingface/trl （Apache-2.0）
FROM pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
        "trl>=0.11.0" \
        "transformers>=4.45.0" \
        "peft>=0.12.0" \
        "accelerate>=0.34.0" \
        "datasets>=2.16.0" \
        "sentencepiece>=0.2.0"

COPY job/llm-distillation/ /app/

WORKDIR /app
ENV PYTHONPATH=/app:${PYTHONPATH:-}
ENV PYTHONUNBUFFERED=1
