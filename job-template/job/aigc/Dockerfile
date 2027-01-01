# diffusers 文生图 AIGC 算子镜像（入口 start.py）
# 上游：https://github.com/huggingface/diffusers （Apache-2.0）
FROM pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
        "diffusers>=0.31.0" \
        "transformers>=4.45.0" \
        "accelerate>=0.34.0" \
        "safetensors>=0.4.0" \
        "pillow>=10.4.0"

COPY job/aigc/ /app/

WORKDIR /app
ENV PYTHONPATH=/app:${PYTHONPATH:-}
ENV PYTHONUNBUFFERED=1
