# LLaMA-Factory 大模型训练/评估算子镜像（start.py / start-ppo.py / start-reward.py / start-eval.py）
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

# 算子入口脚本叠加到上游仓库根目录（workdir=/root/llama_factory，command 为 python start*.py）
COPY job/llama-factory/ /root/llama_factory/

WORKDIR /root/llama_factory
ENV PYTHONPATH=/root/llama_factory:/root/llama_factory/src:${PYTHONPATH:-}
ENV PYTHONUNBUFFERED=1
