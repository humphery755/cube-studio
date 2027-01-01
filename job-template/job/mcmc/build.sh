#!/bin/bash

set -ex

# MCMC 贝叶斯推断算子镜像（emcee）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/mcmc:20270101" -f job/mcmc/Dockerfile .
docker push "$hubhost/mcmc:20270101"
