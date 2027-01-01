# swinb-train 算子镜像（MMDetection CascadeMaskRCNN-SwinB 实例分割）
FROM pytorch/pytorch:2.1.0-cuda11.8-cudnn8-runtime

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
        git gcc g++ libgl1 libglib2.0-0 wget ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# 上游 MMDetection 3.x 源码（tools/train.py、tools/test.py）
RUN git clone --depth 1 -b v3.3.0 https://github.com/open-mmlab/mmdetection.git /opt/mmdetection

RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
    openmim==0.3.9 && \
    mim install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
    "mmengine==0.10.4" "mmcv==2.1.0" "mmdet==3.3.0"

COPY job/swinb-train/ /app/

WORKDIR /app
ENV PYTHONPATH=/app:/opt/mmdetection:${PYTHONPATH:-}
ENV PYTHONUNBUFFERED=1

ENTRYPOINT ["python", "train.py"]
