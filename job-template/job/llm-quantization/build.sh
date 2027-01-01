#!/bin/bash

set -ex

# GPTQModel / AutoAWQ / llama.cpp / llm-compressor 大模型量化算子
# 产物名：$hubhost/llm-quantization:20270101（种子 image_name 对齐此名）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/llm-quantization:20270101" -f job/llm-quantization/Dockerfile .
docker push "$hubhost/llm-quantization:20270101"
