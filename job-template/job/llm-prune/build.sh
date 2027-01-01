#!/bin/bash

set -ex

# LLM-Pruner 大模型结构化剪枝算子
# 产物名：$hubhost/llm-prune:20270101（种子 image_name 对齐此名）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/llm-prune:20270101" -f job/llm-prune/Dockerfile .
docker push "$hubhost/llm-prune:20270101"
