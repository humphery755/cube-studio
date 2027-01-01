# paddleocr-train 算子镜像（PaddleOCR PP-OCRv5 rec/det 训练与评估）
FROM python:3.9

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
        git libgl1 libglib2.0-0 libgomp1 wget ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# 上游 PaddleOCR 源码（PP-OCRv5 配置与 tools/train.py、tools/eval.py）
RUN git clone --depth 1 https://github.com/PaddlePaddle/PaddleOCR.git /opt/PaddleOCR

# PaddlePaddle 3.x + PaddleOCR 训练依赖（拉取需联网，网络不可达时构建失败属预期）
RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
    paddlepaddle==3.2.1 paddleocr==3.8.0 \
    shapely==2.0.6 pyclipper==1.3.0.post6 lmdb==1.5.1 imgaug==0.4.0 \
    pyyaml==6.0.2 opencv-python-headless==4.10.0.84 pillow==10.4.0 \
    tqdm==4.67.1 rapidfuzz==3.10.1

COPY job/paddleocr-train/ /app/

WORKDIR /app
ENV PYTHONPATH=/app:${PYTHONPATH:-}
ENV PYTHONUNBUFFERED=1

ENTRYPOINT ["python", "train.py"]
