#!/bin/bash

set -ex

# Ray Tune 超参搜索算子镜像
docker build --network=host -t ccr.ccs.tencentyun.com/cube-studio/hyperparameter-search-ray:20261224 -f job/hyperparameter-search-ray/Dockerfile .
docker push ccr.ccs.tencentyun.com/cube-studio/hyperparameter-search-ray:20261224
