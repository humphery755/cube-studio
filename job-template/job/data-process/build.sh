#!/bin/bash

set -ex

# 特征处理算子镜像（23 个 --process_type 共用一个 launcher）
docker build --network=host -t ccr.ccs.tencentyun.com/cube-studio/data-process:20261215 -f job/data-process/Dockerfile .
docker push ccr.ccs.tencentyun.com/cube-studio/data-process:20261215
