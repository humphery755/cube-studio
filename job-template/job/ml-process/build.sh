#!/bin/bash

set -ex

# 传统机器学习算子镜像（--algorithm 注册表 + train/predict/evaluate/search 四模式）
docker build --network=host -t ccr.ccs.tencentyun.com/cube-studio/ml-process:20261215 -f job/ml-process/Dockerfile .
docker push ccr.ccs.tencentyun.com/cube-studio/ml-process:20261215
