#!/bin/bash

set -ex

# MMoE 多门混合专家模型 算子镜像（基于 torch-rechub，MIT）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/mmoe:20270101" -f job/mmoe/Dockerfile .
docker push "$hubhost/mmoe:20270101"
