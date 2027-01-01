FROM pytorch/pytorch:2.6.0-cuda12.4-cudnn9-runtime

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

# 上游推荐模型库：torch-rechub 1.1.0（MIT），提供 youtube 模型实现
RUN pip config set global.index-url https://mirrors.aliyun.com/pypi/simple && \
    pip install --no-cache-dir torch-rechub==1.1.0

COPY job/rec_common/ /app/rec_common/
COPY job/youtube/ /app/youtube/

WORKDIR /app/youtube
ENV PYTHONPATH=/app:/app/youtube

ENTRYPOINT ["python3", "launcher.py"]
