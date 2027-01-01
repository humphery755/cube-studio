#!/bin/bash

set -ex

# MindSpore 分布式训练算子镜像（提交 Volcano Job）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t $hubhost/mindspore:20270101 -f job/mindspore/Dockerfile .
docker push $hubhost/mindspore:20270101
