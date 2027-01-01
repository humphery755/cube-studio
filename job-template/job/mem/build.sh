#!/bin/bash

set -ex

# 最大熵分类算子镜像（sklearn 特征模板 + LogisticRegression）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/mem:20270101" -f job/mem/Dockerfile .
docker push "$hubhost/mem:20270101"
