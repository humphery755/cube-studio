#!/bin/bash

set -ex

# voice-process 音频清洗/增强/评估算子镜像（3 个模板共用）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
docker build --network=host -t ${hubhost}/voice-process:20270101 -f job/voice-process/Dockerfile .
docker push ${hubhost}/voice-process:20270101
