#!/usr/bin/env bash
set -ex

# 与 serving 族一致的参数化约定：HUBHOST=目标仓库，PUSH=1 推送/0 只构建
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
cd "$(dirname "$0")"
tag=${TAG:-20270101}

# 本次只交付配方与构建脚本，不实际构建镜像（验收口径=脚本正确性+静态单测）
docker build --network=host -t $hubhost/ml-server:$tag .

if [ "${PUSH:-1}" = 1 ]; then
  docker push $hubhost/ml-server:$tag
fi
