#!/bin/bash

set -ex

# 特征工程变换算子镜像（sklearn + feature-engine）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/feature:20270101" -f job/feature/Dockerfile .
docker push "$hubhost/feature:20270101"
