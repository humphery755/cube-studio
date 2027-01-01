FROM python:3.9

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

RUN pip install requests==2.32.3

COPY job/aihub/ /app/

WORKDIR /app
ENV PYTHONPATH=/app:${PYTHONPATH:-}

# 注册（aihub-register）与批量调用（aihub-inference）共用镜像，入口由任务模板 command 指定
ENTRYPOINT ["python3", "launcher.py"]
