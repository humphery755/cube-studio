#!/bin/bash

set -ex

# PLE 渐进式分层提取多任务模型 算子镜像（基于 torch-rechub，MIT）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/ple:20270101" -f job/ple/Dockerfile .
docker push "$hubhost/ple:20270101"
