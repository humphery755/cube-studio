FROM python:3.9

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive
RUN pip config set global.index-url https://mirrors.aliyun.com/pypi/simple && \
    pip install --no-cache-dir pandas==2.2.3 numpy==1.26.4 joblib==1.4.2 && \
    pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.5.1
COPY job/model_compression/ /app/

WORKDIR /app
ENV PYTHONPATH=/app

ENTRYPOINT ["python3", "launcher.py"]
