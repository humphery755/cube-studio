#!/usr/bin/env bash
# app1 场景初始化：设置时区与默认模型目录（镜像启动时复制到 /init.sh 执行）
set -e
export TZ=Asia/Shanghai
export PYTHONUNBUFFERED=1
if [ -z "${MODEL_PATH:-}" ] && [ -f /app/model/model.pkl ]; then
  export MODEL_PATH=/app/model
fi
