# paddlespeech-train 算子镜像（PaddleSpeech FastSpeech2 TTS 微调 + Gradio 推理）
FROM python:3.10

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
        git libsndfile1 ffmpeg wget ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# 上游 PaddleSpeech 源码（fastspeech2 训练/推理脚本）与 Python 包
RUN git clone --depth 1 -b v1.5.0 https://github.com/PaddlePaddle/PaddleSpeech.git /opt/PaddleSpeech

RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
    paddlepaddle==2.6.2 paddlespeech==1.5.0 \
    gradio==4.43.0 pyyaml==6.0.2 jsonlines==4.0.0 yacs==0.1.8 typeguard==2.13.3

COPY job/paddlespeech-train/ /app/

WORKDIR /app
ENV PYTHONPATH=/app:/opt/PaddleSpeech:${PYTHONPATH:-}
ENV PYTHONUNBUFFERED=1

ENTRYPOINT ["python", "train.py"]
