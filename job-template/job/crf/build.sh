#!/bin/bash

set -ex

# CRF 序列标注算子镜像（sklearn-crfsuite）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/crf:20270101" -f job/crf/Dockerfile .
docker push "$hubhost/crf:20270101"
