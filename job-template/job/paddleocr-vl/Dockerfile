FROM python:3.9

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive
# DOCX/HTML 转换依赖（HTML→PDF 需 WeasyPrint 及其系统库）
RUN apt-get update && apt-get install -y --no-install-recommends \
        libreoffice-writer \
        libpango-1.0-0 libpangocairo-1.0-0 libgdk-pixbuf2.0-0 \
        && rm -rf /var/lib/apt/lists/*

# 构建需联网拉取 paddleocr/onnxruntime/paddlepaddle 依赖（网络不可达时如实记档，构建会失败）
RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple \
    paddleocr==2.9.1 \
    paddlepaddle==2.6.1 \
    onnxruntime==1.18.1 \
    weasyprint==62.3 \
    pillow==10.4.0

COPY job/paddleocr-vl/ /app/

WORKDIR /app
ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1

CMD ["python", "start.py"]