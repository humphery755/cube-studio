#!/bin/bash

set -ex

# LLaMA-Factory 大模型 SFT 微调算子（旧模板 qwen2/chatglm4 兼容目录）
# 产物名：$hubhost/llama_factory:20270101（种子 image_name 对齐此名）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/llama_factory:20270101" -f job/llama_factory/Dockerfile .
docker push "$hubhost/llama_factory:20270101"
