# LLaMA-Factory SFT 微调算子镜像（旧模板 llama-factory/qwen2/chatglm4 兼容目录，入口 start.py）
# 上游：https://github.com/hiyouga/LLaMA-Factory （Apache-2.0）
FROM pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

RUN git clone --depth 1 https://github.com/hiyouga/LLaMA-Factory.git /root/llama_factory && \
    cd /root/llama_factory && \
    pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
        -e ".[torch,metrics]" \
        "datasets>=2.16.0" \
        "accelerate>=0.34.0" \
        "peft>=0.12.0"

COPY job/llama_factory/ /root/llama_factory/

WORKDIR /root/llama_factory
ENV PYTHONPATH=/root/llama_factory:/root/llama_factory/src:${PYTHONPATH:-}
ENV PYTHONUNBUFFERED=1
