FROM nvidia/cuda:12.1.0-devel-ubuntu22.04

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-pip \
    libgl1 libglib2.0-0 && \
    rm -rf /var/lib/apt/lists/*
RUN pip3 config set global.index-url https://mirrors.aliyun.com/pypi/simple && \
    pip3 install --no-cache-dir torch==2.5.1 onnx==1.17.0 onnxruntime==1.19.2 \
    ultralytics==8.3.31 openvino==2024.4.0 tensorrt==10.2.0
COPY job/model_convert/ /app/

WORKDIR /app
ENV PYTHONPATH=/app

ENTRYPOINT ["python3", "start.py"]
