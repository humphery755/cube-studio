#!/bin/bash
# G4-9 跳板机容器入口：生成 host key、同步跳板账号、启动 sshd。
# 账号与路由规则由 router.py 从 notebook 表同步/校验。
set -e

# 首次启动生成 host key
if [ ! -f /etc/ssh/ssh_host_rsa_key ]; then
    ssh-keygen -A
fi

# 从 notebook 表同步跳板 OS 账号（<notebook名>-<owner>，供 sshd 按客户端用户名匹配）
python3 /opt/jumpserver/router.py sync-users

# 启动 sshd（前台）
exec /usr/sbin/sshd -D -e -f /etc/ssh/sshd_config