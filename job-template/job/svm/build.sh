#!/bin/bash

set -ex

# SVM 分类/回归算子镜像（sklearn SVC/SVR）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/svm:20270101" -f job/svm/Dockerfile .
docker push "$hubhost/svm:20270101"
