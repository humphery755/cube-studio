#!/bin/bash

set -ex

# 模型压缩算子镜像（PyTorch 剪枝/动态量化）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/model-compression:20270101" -f job/model_compression/Dockerfile .
docker push "$hubhost/model-compression:20270101"
