# Meta torchtune Llama3 LoRA 微调算子镜像（入口 start.py）
# 上游：https://github.com/pytorch/torchtune （BSD-3-Clause）
FROM pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
        "torchtune>=0.4.0" \
        "torchao>=0.7.0" \
        "datasets>=2.16.0" \
        "sentencepiece>=0.2.0" \
        "huggingface_hub>=0.25.0"

COPY job/llama3/ /app/

WORKDIR /app
ENV PYTHONPATH=/app:${PYTHONPATH:-}
ENV PYTHONUNBUFFERED=1
