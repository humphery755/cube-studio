#!/bin/bash

set -ex

# NLP 数据处理算子族（6 官方 + question-* 3 个运行文件共用一镜像）
# 产物名：$IMAGE_REGISTRY/nlp-process:20261226（种子 image_name 对齐此名）
IMAGE_REGISTRY="${IMAGE_REGISTRY:?请设置镜像仓库前缀 IMAGE_REGISTRY}"
docker build --network=host -t "$IMAGE_REGISTRY/nlp-process:20261226" \
    -f job/nlp-process/Dockerfile .
docker push "$IMAGE_REGISTRY/nlp-process:20261226"