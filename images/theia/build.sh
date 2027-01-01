#!/usr/bin/env bash
set -ex

# 与 serving 族一致的参数化约定：HUBHOST=目标仓库，PUSH=1 推送/0 只构建
# theia 族有依赖顺序：cpu-theia(基础) → 其余四档（base 档叠加在其上）
# L33-1：MULTI_ARCH=1 走 buildx 双架构（linux/amd64,linux/arm64，统一 tag 即 manifest）；
# 默认 MULTI_ARCH=0 保留原 amd64 单架构构建
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
cd "$(dirname "$0")"
MULTI_ARCH=${MULTI_ARCH:-0}

build_and_push() {
  local tag="$1" dockerfile="$2"
  if [ "$MULTI_ARCH" = 1 ]; then
    if [ "${PUSH:-1}" != 1 ]; then
      echo "MULTI_ARCH=1 需要 PUSH=1（buildx 多架构输出只能推送）" >&2
      exit 1
    fi
    docker buildx build --platform linux/amd64,linux/arm64 --network=host --allow=network.host \
      -t "$tag" -f "$dockerfile" --push .
  else
    docker build --network=host -t "$tag" -f "$dockerfile" .
    if [ "${PUSH:-1}" = 1 ]; then
      docker push "$tag"
    fi
  fi
}

# 基础档：theia-python（node 底座，其余档的 FROM）
build_and_push $hubhost/theia-python Dockerfile-cpu-theia

build_and_push $hubhost/notebook:vscode-ubuntu-node-base Dockerfile-node-base
build_and_push $hubhost/notebook:vscode-ubuntu-gpu-theia Dockerfile-gpu-theia
build_and_push $hubhost/notebook:vscode-ubuntu-cpu-base Dockerfile-cpu-base
build_and_push $hubhost/notebook:vscode-ubuntu-gpu-base Dockerfile-gpu-base
