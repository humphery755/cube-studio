FROM python:3.9

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive
RUN pip config set global.index-url https://mirrors.aliyun.com/pypi/simple && \
    pip install "ray[tune]==2.35.0" scikit-learn==1.5.2 pandas==2.2.3
COPY job/hyperparameter-search-ray/ /app/

WORKDIR /app
ENV PYTHONPATH=/app

ENTRYPOINT ["python3", "launcher.py"]
