#!/bin/bash

set -ex

# Apriori 关联规则挖掘算子镜像（mlxtend）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/apriori:20270101" -f job/apriori/Dockerfile .
docker push "$hubhost/apriori:20270101"
