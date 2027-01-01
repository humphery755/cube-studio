#!/bin/bash

set -ex

# optimum-benchmark 大模型推理性能压测算子
# 产物名：$hubhost/llm-benchmark:20270101（种子 image_name 对齐此名）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/llm-benchmark:20270101" -f job/llm-benchmark/Dockerfile .
docker push "$hubhost/llm-benchmark:20270101"
