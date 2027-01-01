#!/usr/bin/env bash
set -euo pipefail

# 与 serving / nni 族一致的参数化约定：HUBHOST=目标仓库，PUSH=1 推送 / 0 只构建
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
tag=${TAG:-20270101}
image="$hubhost/data-analysis-runner:$tag"

cd "$(dirname "$0")"

docker build --network=host -t "$image" .

if [ "${PUSH:-1}" = 1 ]; then
  docker push "$image"
fi
