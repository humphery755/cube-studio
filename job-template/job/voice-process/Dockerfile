# voice-process 算子镜像（音频数据集清洗/增强/质量评估，3 个运行文件共用）
FROM python:3.9

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
        libsndfile1 ffmpeg \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
    numpy==1.26.4 scipy==1.11.4 librosa==0.10.2.post1 soundfile==0.12.1 \
    noisereduce==3.0.3 pyloudnorm==0.1.1 matplotlib==3.9.2

COPY job/voice-process/ /app/

WORKDIR /app
ENV PYTHONPATH=/app:${PYTHONPATH:-}
ENV PYTHONUNBUFFERED=1

# 各运行文件由种子 job_template_command 指定入口
# （python clean-audio-dataset.py / augment-audio-dataset.py / audio-dataset-eval.py）
