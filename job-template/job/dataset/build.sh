#!/bin/bash

set -ex

docker build --network=host -t ccr.ccs.tencentyun.com/cube-studio/dataset:20250301 -f job/dataset/Dockerfile .
docker push ccr.ccs.tencentyun.com/cube-studio/dataset:20250301



