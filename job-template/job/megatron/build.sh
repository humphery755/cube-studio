#!/bin/bash

set -ex

# Megatron 分布式训练算子镜像（提交 Volcano Job，支持 --cluster 多角色）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t $hubhost/megatron:20270101 -f job/megatron/Dockerfile .
docker push $hubhost/megatron:20270101
