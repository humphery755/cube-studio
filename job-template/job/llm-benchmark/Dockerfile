# optimum-benchmark 大模型推理性能压测算子镜像（入口 start.py）
# 上游：https://github.com/huggingface/optimum-benchmark （Apache-2.0）
FROM pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
        "optimum-benchmark[bitsandbytes]>=0.6.0" \
        "bitsandbytes>=0.44.0" \
        "transformers>=4.45.0" \
        "accelerate>=0.34.0" \
        "sentencepiece>=0.2.0"

COPY job/llm-benchmark/ /app/

WORKDIR /app
ENV PYTHONPATH=/app:${PYTHONPATH:-}
ENV PYTHONUNBUFFERED=1
