#!/bin/bash
# 镜像构建（产物 tag 对齐种子 image_name）
set -e
docker build --network=host -t ccr.ccs.tencentyun.com/cube-studio/label-studio-import:python3.9 .
