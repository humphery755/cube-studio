#!/bin/bash

set -ex

# paddlespeech 训练评估算子镜像（PaddleSpeech FastSpeech2 TTS）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t ${hubhost}/paddlespeech-train:20270101 -f job/paddlespeech-train/Dockerfile .
docker push ${hubhost}/paddlespeech-train:20270101
