#!/bin/bash

set -ex

# 因子分解机推荐算子镜像（lightfm）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/fm:20270101" -f job/fm/Dockerfile .
docker push "$hubhost/fm:20270101"
