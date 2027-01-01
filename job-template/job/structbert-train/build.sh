#!/bin/bash

set -ex

# structbert 文本分类训练/评估算子镜像（ModelScope nlp-base-trainer）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t ${hubhost}/structbert-train:20270101 -f job/structbert-train/Dockerfile .
docker push ${hubhost}/structbert-train:20270101
