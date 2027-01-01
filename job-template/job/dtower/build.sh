#!/bin/bash

set -ex

# DTower 双塔召回模型（上游 DSSM 实现） 算子镜像（基于 torch-rechub，MIT）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/dtower:20270101" -f job/dtower/Dockerfile .
docker push "$hubhost/dtower:20270101"
