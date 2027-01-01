#!/bin/bash

set -ex

# DeepSpeed 分布式训练算子镜像（提交 Volcano Job）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t $hubhost/deepspeed:20270101 -f job/deepspeed/Dockerfile .
docker push $hubhost/deepspeed:20270101
