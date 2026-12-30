FROM python:3.9

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive
# DOCX/HTML 转换依赖（HTML→PDF 需 WeasyPrint 及其系统库）
RUN apt-get update && apt-get install -y --no-install-recommends \
        libreoffice-writer \
        libgl1 \
        libpango-1.0-0 libpangocairo-1.0-0 libgdk-pixbuf-2.0-0 \
        && rm -rf /var/lib/apt/lists/*

# 构建需联网拉取 paddleocr/paddlepaddle 依赖（网络不可达时如实记档，构建会失败）
# PaddleOCR-VL 需 paddleocr[doc-parser]>=3.8.0 + paddlepaddle>=3.2.1（paddleocr 2.x 无 PaddleOCRVL 类）
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple \
    "paddleocr[doc-parser]==3.8.0" \
    paddlepaddle==3.2.1 \
    onnxruntime==1.18.1 \
    weasyprint==62.3 \
    pillow==10.4.0

COPY job/paddleocr-vl/ /app/

WORKDIR /app
ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1

CMD ["python", "start.py"]