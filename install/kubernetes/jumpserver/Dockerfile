# encoding: utf-8
# G4-9 notebook SSH 跳板机：通用 sshd 基础镜像（ubuntu22.04 + openssh-server + nc + pymysql）
# 构建镜像（不在功能批次内构建，部署时执行）：
#   docker build --network=host -t ccr.ccs.tencentyun.com/cube-studio/jumpserver-sshd:ubuntu22.04 .
FROM ubuntu:22.04

ENV TZ=Asia/Shanghai
ENV DEBIAN_FRONTEND=noninteractive

RUN apt update -y \
    && apt install -y -f --no-install-recommends openssh-server netcat-openbsd python3 python3-pip locales \
    && locale-gen zh_CN.utf8 \
    && pip3 install pymysql==1.1.1 \
    && rm -rf /tmp/* /var/tmp/* /root/.cache

ENV LANG=zh_CN.UTF-8

# 路由层与 sshd 配置由 configmap 挂载（见 configmap.yaml），镜像只承载运行时依赖
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh \
    && mkdir -p /run/sshd /opt/jumpserver

EXPOSE 22

ENTRYPOINT ["/entrypoint.sh"]