#!/bin/bash

set -ex

# YouTubeDNN 召回模型 算子镜像（基于 torch-rechub，MIT）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t "$hubhost/youtube:20270101" -f job/youtube/Dockerfile .
docker push "$hubhost/youtube:20270101"
