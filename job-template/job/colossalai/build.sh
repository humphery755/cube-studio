#!/bin/bash

set -ex

# ColossalAI 分布式训练算子镜像（提交 Volcano Job）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t $hubhost/colossalai:20270101 -f job/colossalai/Dockerfile .
docker push $hubhost/colossalai:20270101
