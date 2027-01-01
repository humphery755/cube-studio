# OpenCompass 大模型评测算子镜像（入口 start.py）
# 上游：https://github.com/open-compass/opencompass （Apache-2.0）
FROM pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
        "opencompass>=0.3.5" \
        "datasets>=2.16.0" \
        "accelerate>=0.34.0" \
        "sentencepiece>=0.2.0" \
        "einops>=0.8.0" \
        "tiktoken>=0.7.0"

COPY job/opencompass/ /app/

WORKDIR /app
ENV PYTHONPATH=/app:${PYTHONPATH:-}
ENV PYTHONUNBUFFERED=1
