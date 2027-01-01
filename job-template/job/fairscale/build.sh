#!/bin/bash

set -ex

# FairScale 分布式训练算子镜像（提交 Kubeflow PyTorchJob）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t $hubhost/fairscale:20270101 -f job/fairscale/Dockerfile .
docker push $hubhost/fairscale:20270101
