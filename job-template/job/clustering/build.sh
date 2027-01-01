#!/bin/bash

set -ex

# 聚类算子镜像（sklearn KMeans/DBSCAN/层次聚类）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/clustering:20270101" -f job/clustering/Dockerfile .
docker push "$hubhost/clustering:20270101"
