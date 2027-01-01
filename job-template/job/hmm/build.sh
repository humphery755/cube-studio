#!/bin/bash

set -ex

# 隐马尔可夫模型算子镜像（hmmlearn）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/hmm:20270101" -f job/hmm/Dockerfile .
docker push "$hubhost/hmm:20270101"
