#!/bin/bash

set -ex

# paddleocr-vl 文档/图片转 Markdown 算子（start.py 入口）
# 产物名：registry.tydic.com/cube-studio/paddleocr-vl:20261226（种子 image_name 对齐此名）
# 注意：构建需联网拉取 paddleocr/paddlepaddle 及 In-house 模型依赖；
#       网络不可达时构建失败属预期（如实记档，不静默跳过）。
docker build --network=host -t registry.tydic.com/cube-studio/paddleocr-vl:20261226 \
    -f job/paddleocr-vl/Dockerfile .
docker push registry.tydic.com/cube-studio/paddleocr-vl:20261226