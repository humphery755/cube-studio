# yolo26 目标检测算子镜像（Ultralytics YOLO26）
# 依赖：torch/ultralytics/fastapi/gradio/ffmpeg/mediamtx（RTSP demo 推流用）
FROM ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda11.8.0-cudnn8-python3.9

ARG TARGETARCH=amd64
ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update -y && apt-get install -y --no-install-recommends \
        ffmpeg libgl1 libglib2.0-0 wget ca-certificates python3-dev \
    && rm -rf /var/lib/apt/lists/*

# MediaMTX：--rtsp demo 模式本地 RTSP/RTMP/HLS/WebRTC 服务
RUN set -eux; \
    case "${TARGETARCH}" in \
      arm64) MM_ARCH=arm64 ;; \
      *) MM_ARCH=amd64 ;; \
    esac; \
    wget -q -O /tmp/mediamtx.tar.gz \
      "https://github.com/bluenviron/mediamtx/releases/download/v1.9.3/mediamtx_v1.9.3_linux_${MM_ARCH}.tar.gz"; \
    tar -xzf /tmp/mediamtx.tar.gz -C /usr/local/bin mediamtx; \
    rm -f /tmp/mediamtx.tar.gz; \
    chmod +x /usr/local/bin/mediamtx

RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
    torch==2.5.1 torchvision==0.20.1 ultralytics==8.4.271 \
    fastapi==0.115.6 uvicorn==0.34.0 gradio==4.43.0 \
    pyyaml==6.0.2 opencv-python-headless==4.10.0.84 pillow==10.4.0 \
    requests==2.32.3 python-multipart==0.0.12 && \
    pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple "pydantic==2.10.6"

# 预下载 YOLO26 官方权重（n/s/m/l/x）与绘图字体
RUN mkdir -p /yolo26 /root/.config/Ultralytics && cd /yolo26 && \
    for s in n s m l x; do \
      wget -q "https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo26${s}.pt"; \
    done && \
    wget -q -O /root/.config/Ultralytics/Arial.ttf https://ultralytics.com/assets/Arial.ttf

COPY job/yolo26/ /yolo26/

WORKDIR /yolo26
ENV PYTHONPATH=/yolo26:${PYTHONPATH:-}
ENV PYTHONUNBUFFERED=1

ENTRYPOINT ["python", "train.py"]
