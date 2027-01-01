#!/bin/bash

set -ex

# AIHub 算子镜像：注册（launcher.py）与批量调用（client.py）
docker build --network=host -t ccr.ccs.tencentyun.com/cube-studio/aihub:20270101 -f job/aihub/Dockerfile .
docker push ccr.ccs.tencentyun.com/cube-studio/aihub:20270101
