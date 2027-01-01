#!/bin/bash

set -ex

# garak 大模型安全 / 越狱评估算子
# 产物名：$hubhost/llm-safety-eval:20270101（种子 image_name 对齐此名）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/llm-safety-eval:20270101" -f job/llm-safety-eval/Dockerfile .
docker push "$hubhost/llm-safety-eval:20270101"
