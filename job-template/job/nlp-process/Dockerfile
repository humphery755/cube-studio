FROM python:3.9

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive
RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
    jieba==0.42.1 \
    opencc-python-reimplemented==0.1.7 \
    requests==2.32.3 \
    openai==1.34.0 \
    'httpx<0.28' \
    matplotlib==3.9.2

COPY job/nlp-process/ /app/

WORKDIR /app
ENV PYTHONPATH=/app

# 各运行文件由种子 job_template_command 指定入口（python clean-data.py 等），不设固定 CMD