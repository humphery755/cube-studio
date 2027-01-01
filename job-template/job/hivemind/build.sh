#!/bin/bash

set -ex

# Hivemind 分布式训练算子镜像（提交 Kubeflow PyTorchJob）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t $hubhost/hivemind:20270101 -f job/hivemind/Dockerfile .
docker push $hubhost/hivemind:20270101
