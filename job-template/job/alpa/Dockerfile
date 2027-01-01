FROM nvidia/cuda:12.1.1-cudnn8-runtime-ubuntu22.04

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

ARG TARGETARCH
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-pip python3-dev wget ca-certificates git \
    && ln -s /usr/bin/python3 /usr/bin/python \
    && rm -rf /var/lib/apt/lists/*
RUN wget https://github.com/stern/stern/releases/download/v1.33.1/stern_1.33.1_linux_${TARGETARCH}.tar.gz \
    && tar -zxvf stern_1.33.1_linux_${TARGETARCH}.tar.gz \
    && rm stern_1.33.1_linux_${TARGETARCH}.tar.gz \
    && chmod +x stern && mv stern /usr/bin/stern

# 基于 CUDA 官方镜像 + Alpa 官方 PyPI 发布安装（JAX CUDA 轮子 + Ray）
RUN python3 -m pip install --upgrade pip && \
    python3 -m pip install "jax[cuda12_pip]" alpa==0.2.3 "ray[default]" \
        kubernetes==28.1.0 psutil==7.0.0

COPY job/alpa/ /app/
COPY job/pkgs /app/job/pkgs
WORKDIR /app
ENV PYTHONPATH=/app:${PYTHONPATH:-}

ENTRYPOINT ["python3", "launcher.py"]
