#!/bin/bash

set -ex

# Baichuan2 微调算子镜像（提交 Volcano Job，微调命令走 DeepSpeed）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t $hubhost/baichuan2:20270101 -f job/baichuan2/Dockerfile .
docker push $hubhost/baichuan2:20270101
