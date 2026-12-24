#!/bin/bash

set -ex

# NNI 超参搜索算子镜像
docker build --network=host -t ccr.ccs.tencentyun.com/cube-studio/hyperparameter-search-nni:20261224 -f job/hyperparameter-search-nni/Dockerfile .
docker push ccr.ccs.tencentyun.com/cube-studio/hyperparameter-search-nni:20261224
