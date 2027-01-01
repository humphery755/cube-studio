# 数据分析任务流运行镜像（workflow=data_analysis / etl）
# 构建：
#   docker buildx build --platform linux/amd64,linux/arm64 \
#     -t ccr.ccs.tencentyun.com/cube-studio/data-analysis-runner:20270101 . --push
# 或使用同目录 build.sh（支持 HUBHOST / PUSH 环境变量）
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai \
    PIPELINE_RESULTS_ROOT=/pipeline_results

RUN apt-get update && apt-get install -y --no-install-recommends \
        gcc libsasl2-dev libpq-dev curl tzdata \
    && ln -snf /usr/share/zoneinfo/$TZ /etc/localtime \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple/ \
    --trusted-host mirrors.aliyun.com -r /app/requirements.txt

COPY app/ /app/

RUN mkdir -p /etc/dag /pipeline_results

CMD ["python", "/app/runner.py", "/etc/dag/dag.json"]
