#!/usr/bin/env bash
set -ex

# 与 serving 族一致的参数化约定：HUBHOST=目标仓库，PUSH=1 推送/0 只构建
# L33-1：MULTI_ARCH=1 走 buildx 双架构（linux/amd64,linux/arm64，统一 tag 即 manifest）；
# 默认 MULTI_ARCH=0 保留原 amd64 单架构构建
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
cd "$(dirname "$0")"
MULTI_ARCH=${MULTI_ARCH:-0}
TARGETARCH=${TARGETARCH:-amd64}

if [ "$MULTI_ARCH" = 1 ]; then
  if [ "${PUSH:-1}" != 1 ]; then
    echo "MULTI_ARCH=1 需要 PUSH=1（buildx 多架构输出只能推送）" >&2
    exit 1
  fi
  docker buildx build --platform linux/amd64,linux/arm64 --network=host --allow=network.host \
    -t $hubhost/nni:20250601 . --push
else
  docker build --network=host -t $hubhost/nni:20250601 --build-arg TARGETARCH=$TARGETARCH .
  if [ "${PUSH:-1}" = 1 ]; then
    docker push $hubhost/nni:20250601
  fi
fi
