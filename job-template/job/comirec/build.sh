#!/bin/bash

set -ex

# ComiRec 多兴趣召回 算子镜像（基于 torch-rechub，MIT）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/comirec:20270101" -f job/comirec/Dockerfile .
docker push "$hubhost/comirec:20270101"
