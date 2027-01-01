# vit-train 算子镜像（ViT 图像分类训练/评估）
FROM python:3.9

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
    torch==2.5.1 torchvision==0.20.1 transformers==4.46.3 accelerate==1.1.1 \
    pillow==10.4.0 numpy==1.26.4 scikit-learn==1.5.2

COPY job/vit-train/ /app/

WORKDIR /app
ENV PYTHONPATH=/app:${PYTHONPATH:-}
ENV PYTHONUNBUFFERED=1

ENTRYPOINT ["python", "train.py"]
