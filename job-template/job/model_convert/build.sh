#!/bin/bash

set -ex

# 模型转换算子镜像（ONNX/INT8/OpenVINO/TensorRT 首版档；按需档见 README）
docker build --network=host -t ccr.ccs.tencentyun.com/cube-studio/model-convert:20261224 -f job/model_convert/Dockerfile .
docker push ccr.ccs.tencentyun.com/cube-studio/model-convert:20261224
