#!/bin/bash

set -ex

# swinb 实例分割训练/评估算子镜像（MMDetection CascadeMaskRCNN-SwinB）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t ${hubhost}/swinb-train:20270101 -f job/swinb-train/Dockerfile .
docker push ${hubhost}/swinb-train:20270101
