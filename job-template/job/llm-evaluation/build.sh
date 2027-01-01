#!/bin/bash

set -ex

# lm-evaluation-harness 大模型自动评测与报告算子
# 产物名：$hubhost/llm-evaluation:20270101（种子 image_name 对齐此名）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/llm-evaluation:20270101" -f job/llm-evaluation/Dockerfile .
docker push "$hubhost/llm-evaluation:20270101"
