#!/bin/bash

set -ex

# LLaMA-Factory 大模型 SFT / PPO / RM / eval 算子族（4 个运行文件共用一镜像）
# 产物名：$hubhost/llama-factory:20270101（种子 image_name 对齐此名）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/llama-factory:20270101" -f job/llama-factory/Dockerfile .
docker push "$hubhost/llama-factory:20270101"
