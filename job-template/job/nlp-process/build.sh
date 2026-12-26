#!/bin/bash

set -ex

# NLP 数据处理算子族（6 官方 + question-* 3 个运行文件共用一镜像）
# 产物名：registry.tydic.com/cube-studio/nlp-process:20261226（种子 image_name 对齐此名）
docker build --network=host -t registry.tydic.com/cube-studio/nlp-process:20261226 \
    -f job/nlp-process/Dockerfile .
docker push registry.tydic.com/cube-studio/nlp-process:20261226