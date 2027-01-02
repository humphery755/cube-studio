# CubeStudio ml-server：sklearn / xgboost / PMML(R) 统一推理服务镜像
# 推理运行时采用 Seldon MLServer（Apache-2.0）与 pypmml（Apache-2.0），server.py 为薄封装
# 构建：bash build.sh（默认 tag: ccr.ccs.tencentyun.com/cube-studio/ml-server:20270101）
FROM python:3.11-slim

ENV DEBIAN_FRONTEND=noninteractive \
    TZ=Asia/Shanghai \
    PYTHONUNBUFFERED=1

# xgboost/lightgbm 依赖 libgomp
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple \
    && pip install --no-cache-dir -r /app/requirements.txt \
    && rm -rf /root/.cache

COPY server.py /app/server.py
RUN mkdir -p /config

EXPOSE 80

# 平台契约：配置挂载到 /config/config.json，服务监听 80
CMD ["python", "server.py", "--config_path", "/config/config.json"]
