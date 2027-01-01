#!/bin/bash

set -ex

# deep-learning-framework（mindformers 子框架）分布式训练算子镜像
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t $hubhost/deep-learning-framework:20270101 -f job/deep-learning-framework/Dockerfile .
docker push $hubhost/deep-learning-framework:20270101
