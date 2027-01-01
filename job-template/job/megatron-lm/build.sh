#!/bin/bash

set -ex

# Megatron-LM 分布式训练算子镜像（提交 Kubeflow MPIJob）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t $hubhost/megatron-lm:20270101 -f job/megatron-lm/Dockerfile .
docker push $hubhost/megatron-lm:20270101
