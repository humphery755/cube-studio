FROM python:3.9

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive
RUN pip config set global.index-url https://mirrors.aliyun.com/pypi/simple && \
    pip install --no-cache-dir pandas==2.2.3 numpy==1.26.4 joblib==1.4.2 scikit-learn==1.5.2 sklearn-crfsuite==0.5.0
COPY job/crf/ /app/

WORKDIR /app
ENV PYTHONPATH=/app

ENTRYPOINT ["python3", "launcher.py"]
