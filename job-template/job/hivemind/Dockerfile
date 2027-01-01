FROM pytorch/pytorch:2.3.1-cuda12.1-cudnn8-runtime

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

ARG TARGETARCH
RUN apt-get update && apt-get install -y --no-install-recommends \
        wget ca-certificates build-essential \
    && rm -rf /var/lib/apt/lists/*
RUN wget https://github.com/stern/stern/releases/download/v1.33.1/stern_1.33.1_linux_${TARGETARCH}.tar.gz \
    && tar -zxvf stern_1.33.1_linux_${TARGETARCH}.tar.gz \
    && rm stern_1.33.1_linux_${TARGETARCH}.tar.gz \
    && chmod +x stern && mv stern /usr/bin/stern

# 基于 PyTorch 官方镜像 + Hivemind 官方 PyPI 发布安装
RUN python3 -m pip install --upgrade pip && \
    python3 -m pip install hivemind==1.1.12 kubernetes==28.1.0 psutil==7.0.0

COPY job/hivemind/ /app/
COPY job/pkgs /app/job/pkgs
WORKDIR /app
ENV PYTHONPATH=/app:${PYTHONPATH:-}

ENTRYPOINT ["python3", "launcher.py"]
