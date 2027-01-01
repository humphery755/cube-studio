#!/bin/bash

set -ex

# Alpa 分布式训练算子镜像（提交 Volcano Job，Ray 组网）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t $hubhost/alpa:20270101 -f job/alpa/Dockerfile .
docker push $hubhost/alpa:20270101
