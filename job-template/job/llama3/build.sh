#!/bin/bash

set -ex

# Meta torchtune Llama3 LoRA 微调算子
# 产物名：$hubhost/llama3:20270101（种子 image_name 对齐此名）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/llama3:20270101" -f job/llama3/Dockerfile .
docker push "$hubhost/llama3:20270101"
