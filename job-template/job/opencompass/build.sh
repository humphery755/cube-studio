#!/bin/bash

set -ex

# OpenCompass 大模型评测算子
# 产物名：$hubhost/opencompass:20270101（种子 image_name 对齐此名）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/opencompass:20270101" -f job/opencompass/Dockerfile .
docker push "$hubhost/opencompass:20270101"
