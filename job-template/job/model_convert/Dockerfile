FROM nvidia/cuda:12.1.0-devel-ubuntu22.04

# 构建期网络代理透传（宿主 127.0.0.1:10086 等），不传构建参数时为空、行为不变
ARG HTTP_PROXY
ARG HTTPS_PROXY
ENV http_proxy=$HTTP_PROXY https_proxy=$HTTPS_PROXY

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-pip \
    libgl1 libglib2.0-0 && \
    rm -rf /var/lib/apt/lists/*
RUN pip3 config set global.index-url https://mirrors.aliyun.com/pypi/simple && \
    env -u http_proxy -u https_proxy \
    pip3 install --no-cache-dir --timeout 60 --retries 5 \
    torch==2.5.1 onnx==1.17.0 onnxruntime==1.19.2 \
    ultralytics==8.3.31 openvino==2024.4.0 tensorrt==10.2.0
COPY job/model_convert/ /app/

WORKDIR /app
ENV PYTHONPATH=/app

ENTRYPOINT ["python3", "start.py"]
