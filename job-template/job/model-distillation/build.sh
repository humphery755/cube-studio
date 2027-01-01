#!/bin/bash

set -ex

# TRL 模型蒸馏算子
# 产物名：$hubhost/model-distillation:20270101（种子 image_name 对齐此名）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/model-distillation:20270101" -f job/model-distillation/Dockerfile .
docker push "$hubhost/model-distillation:20270101"
