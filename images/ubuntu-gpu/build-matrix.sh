#!/usr/bin/env bash
set -ex

# L68-1 python × cuda 基础镜像矩阵构建入口
# 复用现有 images/ubuntu-gpu/cuda/Dockerfile 与 cuda/python/Dockerfile（不新写装 Python 逻辑），
# 按 CUDA 版本 × Python 版本循环构建。
# 用法：
#   bash build-matrix.sh                 # buildx 多架构构建并推送全部
#   bash build-matrix.sh --list          # 只打印 tag 清单
#   MULTI_ARCH=0 PUSH=0 bash build-matrix.sh   # 单架构本地构建（tag 带 -amd64 后缀）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
cd "$(dirname "$0")"
PUSH=${PUSH:-1}
MULTI_ARCH=${MULTI_ARCH:-1}
PLATFORMS=${PLATFORMS:-linux/amd64,linux/arm64}
TARGETARCH=${TARGETARCH:-amd64}

# CUDA 矩阵：<nvidia 官方基础镜像>|<目标 CUDA tag>|<支持 python 版本列表>
CUDA_MATRIX=(
  "nvidia/cuda:11.8.0-cudnn8-devel-ubuntu20.04|cuda11.8.0-cudnn8|3.7,3.8,3.9,3.10,3.11"
  "nvidia/cuda:12.1.0-cudnn8-devel-ubuntu20.04|cuda12.1.0-cudnn8|3.9,3.10,3.11"
  "nvidia/cuda:12.6.3-cudnn-devel-ubuntu22.04|cuda12.6.3-cudnn9|3.9,3.10,3.11"
)

tag_suffix() {
  if [ "$MULTI_ARCH" = 1 ]; then
    echo ""
  else
    echo "-${TARGETARCH}"
  fi
}

list_tags() {
  local spec base cuda_tag pys py suffix
  suffix=$(tag_suffix)
  for spec in "${CUDA_MATRIX[@]}"; do
    IFS='|' read -r base cuda_tag pys <<< "$spec"
    echo "$hubhost/ubuntu-gpu:${cuda_tag}${suffix}"
    for py in ${pys//,/ }; do
      echo "$hubhost/ubuntu-gpu:${cuda_tag}-python${py}${suffix}"
    done
  done
}

if [ "${1:-}" = "--list" ]; then
  list_tags
  exit 0
fi

# 单层构建：MULTI_ARCH=1 用 buildx 多架构；否则 docker build 单架构
build_image() {
  local image="$1" dockerfile="$2"; shift 2
  if [ "$MULTI_ARCH" = 1 ]; then
    if [ "$PUSH" = 1 ]; then
      docker buildx build --platform "$PLATFORMS" --network=host --allow=network.host \
        -t "$image" "$@" -f "$dockerfile" --push .
    else
      docker buildx build --platform "linux/$TARGETARCH" --network=host --allow=network.host \
        -t "$image" "$@" -f "$dockerfile" --load .
    fi
  else
    docker build --network=host -t "$image" "$@" -f "$dockerfile" .
    if [ "$PUSH" = 1 ]; then
      docker push "$image"
    fi
  fi
}

spec=""
for spec in "${CUDA_MATRIX[@]}"; do
  IFS='|' read -r base cuda_tag pys <<< "$spec"
  suffix=$(tag_suffix)
  cuda_image="$hubhost/ubuntu-gpu:${cuda_tag}${suffix}"
  echo "=== build ${cuda_image} (FROM ${base}) ==="
  build_image "$cuda_image" cuda/Dockerfile --build-arg FROM_IMAGES="$base"

  for py in ${pys//,/ }; do
    python_image="$hubhost/ubuntu-gpu:${cuda_tag}-python${py}${suffix}"
    echo "=== build ${python_image} (FROM ${cuda_image}, PYTHON_VERSION=python${py}) ==="
    build_image "$python_image" cuda/python/Dockerfile \
      --build-arg FROM_IMAGES="$cuda_image" \
      --build-arg PYTHON_VERSION="python${py}"
  done
done

echo "=== python x cuda base image matrix done ==="
