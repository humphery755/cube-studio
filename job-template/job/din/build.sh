#!/bin/bash

set -ex

# DIN 深度兴趣网络 算子镜像（基于 torch-rechub，MIT）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/din:20270101" -f job/din/Dockerfile .
docker push "$hubhost/din:20270101"
