# lm-evaluation-harness 大模型自动评测与报告算子镜像（入口 start.py）
# 上游：https://github.com/EleutherAI/lm-evaluation-harness （MIT）
FROM pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
        "lm-eval[api]>=0.4.5" \
        "accelerate>=0.34.0" \
        "sentencepiece>=0.2.0" \
        "transformers>=4.45.0"

COPY job/llm-evaluation/ /app/

WORKDIR /app
ENV PYTHONPATH=/app:${PYTHONPATH:-}
ENV PYTHONUNBUFFERED=1
