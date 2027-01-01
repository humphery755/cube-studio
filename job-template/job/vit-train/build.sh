#!/bin/bash

set -ex

# vit 图像分类训练/评估算子镜像（HuggingFace transformers ViT Trainer）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t ${hubhost}/vit-train:20270101 -f job/vit-train/Dockerfile .
docker push ${hubhost}/vit-train:20270101
