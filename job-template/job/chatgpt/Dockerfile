# OpenAI 兼容接口批量调用客户端算子镜像（入口 start.py）
# 上游：openai-python SDK （MIT，https://github.com/openai/openai-python）
FROM python:3.10-slim

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
        "openai>=1.40.0" \
        "httpx>=0.27.0"

COPY job/chatgpt/ /app/

WORKDIR /app
ENV PYTHONPATH=/app:${PYTHONPATH:-}
ENV PYTHONUNBUFFERED=1
