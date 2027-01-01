#!/bin/bash

set -ex

# MIND 多兴趣动态路由召回 算子镜像（基于 torch-rechub，MIT）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/mind:20270101" -f job/mind/Dockerfile .
docker push "$hubhost/mind:20270101"
