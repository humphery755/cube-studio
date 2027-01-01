#!/bin/bash

set -ex

# GPTQModel / AutoAWQ / llm-compressor / llama.cpp 模型量化算子
# 产物名：$hubhost/model-quantization:20270101（种子 image_name 对齐此名）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/model-quantization:20270101" -f job/model-quantization/Dockerfile .
docker push "$hubhost/model-quantization:20270101"
