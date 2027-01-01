# structbert-train 算子镜像（StructBERT 文本分类训练/评估/Gradio 推理）
FROM python:3.9

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
    torch==2.5.1 modelscope==1.40.3 transformers==4.46.3 \
    pandas==2.2.3 scikit-learn==1.5.2 gradio==4.43.0

COPY job/structbert-train/ /app/

WORKDIR /app
ENV PYTHONPATH=/app:${PYTHONPATH:-}
ENV PYTHONUNBUFFERED=1

ENTRYPOINT ["python", "train.py"]
