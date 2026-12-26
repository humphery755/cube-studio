FROM python:3.11-slim

ENV DEBIAN_FRONTEND=noninteractive
ENV TZ Asia/Shanghai
ENV PYTHONUNBUFFERED=1

# 内网离线部署 toxicity 模型时开启（模型文件需打进镜像或挂载）：
# ENV HF_HUB_OFFLINE=1
# ENV TRANSFORMERS_OFFLINE=1

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY app.py scanner.py /app/

ENV PORT=8000
EXPOSE 8000

CMD ["python", "app.py"]