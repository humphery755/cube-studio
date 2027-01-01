#!/bin/bash

set -ex

# 自动学习算子镜像（FLAML 训练 + FastAPI 推理服务）
docker build --network=host -t ccr.ccs.tencentyun.com/cube-studio/automl:20270101 -f job/automl/Dockerfile .
docker push ccr.ccs.tencentyun.com/cube-studio/automl:20270101
