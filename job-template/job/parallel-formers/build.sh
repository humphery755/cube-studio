#!/bin/bash

set -ex

# ParallelFormers 分布式推理/训练算子镜像（提交 Volcano Job）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t $hubhost/parallel-formers:20270101 -f job/parallel-formers/Dockerfile .
docker push $hubhost/parallel-formers:20270101
