#!/bin/bash

set -ex

# 最小生成树算子镜像（networkx）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/mst:20270101" -f job/mst/Dockerfile .
docker push "$hubhost/mst:20270101"
