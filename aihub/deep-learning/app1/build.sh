#!/bin/bash

set -ex

# 构建上下文为仓库根目录（Dockerfile 需要 COPY aihub/src）
docker build --network=host -t ccr.ccs.tencentyun.com/cube-studio/aihub:app1 \
  -f aihub/deep-learning/app1/Dockerfile .
docker push ccr.ccs.tencentyun.com/cube-studio/aihub:app1
