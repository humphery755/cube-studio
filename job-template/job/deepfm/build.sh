#!/bin/bash

set -ex

# DeepFM 深度因子分解机 算子镜像（基于 torch-rechub，MIT）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/deepfm:20270101" -f job/deepfm/Dockerfile .
docker push "$hubhost/deepfm:20270101"
