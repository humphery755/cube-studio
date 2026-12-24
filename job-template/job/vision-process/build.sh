#!/bin/bash

set -ex

# 视觉数据处理算子镜像（7 种 deal_type 共用 launcher.py + image-data-check.py 质量评估）
docker build --network=host -t ccr.ccs.tencentyun.com/cube-studio/vision-process:20261224 -f job/vision-process/Dockerfile .
docker push ccr.ccs.tencentyun.com/cube-studio/vision-process:20261224
