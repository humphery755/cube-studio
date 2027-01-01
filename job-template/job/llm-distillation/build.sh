#!/bin/bash

set -ex

# TRL 硬标签蒸馏 / 知识蒸馏算子
# 产物名：$hubhost/llm-distillation:20270101（种子 image_name 对齐此名）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/llm-distillation:20270101" -f job/llm-distillation/Dockerfile .
docker push "$hubhost/llm-distillation:20270101"
