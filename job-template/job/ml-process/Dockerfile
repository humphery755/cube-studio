FROM python:3.9

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive
RUN pip config set global.index-url https://mirrors.aliyun.com/pypi/simple && \
    pip install pandas==2.2.3 scikit-learn==1.5.2 xgboost==2.1.4 lightgbm==4.5.0 catboost==1.2.7 statsmodels==0.14.4 joblib==1.4.2
COPY job/ml-process/ /app/

WORKDIR /app
ENV PYTHONPATH=/app

ENTRYPOINT ["python3", "launcher.py"]
