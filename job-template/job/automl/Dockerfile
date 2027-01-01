FROM python:3.10-slim

ENV TZ=Asia/Shanghai
ENV PYTHONUNBUFFERED=1
ENV DEBIAN_FRONTEND=noninteractive

# FLAML（MIT）+ 搜索后端（lgbm/xgboost/sklearn/pandas）+ FastAPI 推理服务
RUN pip install --no-cache-dir "flaml[automl]==2.8.0" "fastapi==0.168.5" "uvicorn==0.34.0"

COPY job/automl/ /app/

WORKDIR /app
ENV PYTHONPATH=/app:${PYTHONPATH:-}

# 训练入口 launcher.py、推理服务入口 server.py 由任务模板 command / 推理服务 command 指定
ENTRYPOINT ["python3", "launcher.py"]
