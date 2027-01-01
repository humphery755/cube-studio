FROM python:3.10

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

ARG TARGETARCH
RUN apt-get update && apt-get install -y --no-install-recommends wget ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN wget https://github.com/stern/stern/releases/download/v1.33.1/stern_1.33.1_linux_${TARGETARCH}.tar.gz \
    && tar -zxvf stern_1.33.1_linux_${TARGETARCH}.tar.gz \
    && rm stern_1.33.1_linux_${TARGETARCH}.tar.gz \
    && chmod +x stern && mv stern /usr/bin/stern

# 基于官方 PyPI 发布安装 MindSpore + MindFormers（GPU/Ascend 版本可换官方镜像源或自定义 worker 镜像）
RUN python3 -m pip install --upgrade pip && \
    python3 -m pip install mindspore==2.12.0 mindformers==2.2.0 kubernetes==28.1.0 psutil==7.0.0

COPY job/deep-learning-framework/ /app/
COPY job/pkgs /app/job/pkgs
WORKDIR /app
ENV PYTHONPATH=/app:${PYTHONPATH:-}

# 统一 launcher 镜像不设 ENTRYPOINT，任务模板按启动命令指定 python3 launcher-mindformers.py
