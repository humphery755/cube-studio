#!/bin/bash

set -ex

# OneFlow 分布式训练算子镜像（提交 Kubeflow PyTorchJob 承载 Master/Worker）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t $hubhost/oneflow:20270101 -f job/oneflow/Dockerfile .
docker push $hubhost/oneflow:20270101
