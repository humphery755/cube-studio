# docker build --network=host -t ccr.ccs.tencentyun.com/cube-studio/aihub:app1 -f aihub/deep-learning/app1/Dockerfile .
FROM python:3.11-slim

ENV TZ=Asia/Shanghai
ENV PYTHONUNBUFFERED=1

# aihub SDK（cubestudio）：构建上下文为仓库根目录（见 build.sh）
COPY aihub/src /src
RUN pip install --no-cache-dir /src \
    && pip install --no-cache-dir "scikit-learn==1.9.1" "numpy==1.26.4" "pillow==13.0.0" \
       "fastapi==0.168.5" "uvicorn==0.34.0" "gradio==4.43.0" "celery==5.2.2" "redis==5.0.1"

COPY aihub/deep-learning/app1 /app
COPY aihub/deep-learning/app1/init.sh /init.sh
RUN chmod +x /init.sh

WORKDIR /app
ENV PYTHONPATH=/src:${PYTHONPATH:-}
EXPOSE 80

CMD ["python", "app.py", "web"]
