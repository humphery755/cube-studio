#!/bin/bash

set -ex

# diffusers 文生图 AIGC 算子
# 产物名：$hubhost/aigc:20270101（种子 image_name 对齐此名）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/aigc:20270101" -f job/aigc/Dockerfile .
docker push "$hubhost/aigc:20270101"
