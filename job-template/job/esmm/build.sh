#!/bin/bash

set -ex

# ESMM 全空间多任务模型 算子镜像（基于 torch-rechub，MIT）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/esmm:20270101" -f job/esmm/Dockerfile .
docker push "$hubhost/esmm:20270101"
