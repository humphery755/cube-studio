#!/bin/bash

set -ex

# SVD 降维算子镜像（sklearn TruncatedSVD）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/svd:20270101" -f job/svd/Dockerfile .
docker push "$hubhost/svd:20270101"
