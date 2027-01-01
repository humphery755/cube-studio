#!/bin/bash

set -ex

# OpenAI 兼容接口批量调用客户端算子
# 产物名：$hubhost/chatgpt:20270101（种子 image_name 对齐此名）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/chatgpt:20270101" -f job/chatgpt/Dockerfile .
docker push "$hubhost/chatgpt:20270101"
