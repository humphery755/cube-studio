#!/bin/bash

set -ex

# yolo26 目标检测算子镜像（训练 train.py / 评估 eval-yolo.py / 推理服务 server.py 共用）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t ${hubhost}/yolo26:20270101 -f job/yolo26/Dockerfile .
docker push ${hubhost}/yolo26:20270101
