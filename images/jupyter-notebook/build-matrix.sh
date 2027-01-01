#!/usr/bin/env bash
set -ex

# L48-9 多环境 notebook 镜像矩阵构建入口
# 矩阵：Python 官方镜像（2.7/3.6/3.7/3.8/3.9/3.10）+ Jupyter Docker Stacks（R）+ Julia 官方镜像 + CubeStudio 专有环境
# 用法：
#   bash build-matrix.sh                 # 构建并推送全部（默认 multi-arch buildx）
#   bash build-matrix.sh --list          # 只打印 tag 清单
#   PUSH=0 MULTI_ARCH=0 bash build-matrix.sh   # 本地单架构构建（tag 带 -amd64 后缀）
#   HUBHOST=my.registry/cube-studio TAG=20270101 bash build-matrix.sh
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
cd "$(dirname "$0")"
TAG=${TAG:-20270101}
PUSH=${PUSH:-1}
MULTI_ARCH=${MULTI_ARCH:-1}
PLATFORMS=${PLATFORMS:-linux/amd64,linux/arm64}

# python 版本矩阵：<短版本>|<Dockerfile>|<Python 官方基础镜像>
PYTHON_MATRIX=(
  "27|Dockerfile-py27|python:2.7-slim"
  "36|Dockerfile-py36|python:3.6-slim"
  "37|Dockerfile-py37|python:3.7-slim"
  "38|Dockerfile-py38|python:3.8-slim"
  "39|Dockerfile-py39|python:3.9-slim"
  "310|Dockerfile-py310|python:3.10-slim"
)

# 其余多环境配方：<tag前缀>|<Dockerfile>|<基础镜像>
OTHER_MATRIX=(
  "jupyter-r|Dockerfile-r|quay.io/jupyter/r-notebook:2024-10-07"
  "jupyter-julia|Dockerfile-julia|julia:1.10.5"
  "jupyter-cubestudio-env|Dockerfile-cubestudio-env|quay.io/jupyter/minimal-notebook:2024-10-07"
)

list_tags() {
  local spec py prefix dockerfile base
  for spec in "${PYTHON_MATRIX[@]}"; do
    IFS='|' read -r py dockerfile base <<< "$spec"
    if [ "$MULTI_ARCH" = 1 ]; then
      echo "$hubhost/notebook:jupyter-py${py}-${TAG}"
    else
      echo "$hubhost/notebook:jupyter-py${py}-${TAG}-amd64"
    fi
  done
  for spec in "${OTHER_MATRIX[@]}"; do
    IFS='|' read -r prefix dockerfile base <<< "$spec"
    if [ "$MULTI_ARCH" = 1 ]; then
      echo "$hubhost/notebook:${prefix}-${TAG}"
    else
      echo "$hubhost/notebook:${prefix}-${TAG}-amd64"
    fi
  done
}

if [ "${1:-}" = "--list" ]; then
  list_tags
  exit 0
fi

# 构建并推送单个配方；MULTI_ARCH=1 走 buildx 双架构（统一 tag 即 manifest），
# MULTI_ARCH=0 走 docker build 单架构（成员镜像 tag 带 -amd64/-arm64）
build_one() {
  local tag="$1" dockerfile="$2" base_image="$3"
  local image="$hubhost/notebook:$tag"
  if [ "$MULTI_ARCH" = 1 ]; then
    if [ "$PUSH" = 1 ]; then
      docker buildx build --platform "$PLATFORMS" --network=host --allow=network.host \
        --build-arg BASE_IMAGE="$base_image" -f "$dockerfile" -t "$image" --push .
    else
      docker buildx build --platform linux/amd64 --network=host --allow=network.host \
        --build-arg BASE_IMAGE="$base_image" -f "$dockerfile" -t "$image-amd64" --load .
    fi
  else
    docker build --network=host --build-arg BASE_IMAGE="$base_image" -f "$dockerfile" -t "$image-amd64" .
    if [ "$PUSH" = 1 ]; then
      docker push "$image-amd64"
    fi
  fi
}

spec=""
for spec in "${PYTHON_MATRIX[@]}"; do
  IFS='|' read -r py dockerfile base <<< "$spec"
  echo "=== build notebook:jupyter-py${py}-${TAG} (FROM ${base}) ==="
  build_one "jupyter-py${py}-${TAG}" "$dockerfile" "$base"
done

for spec in "${OTHER_MATRIX[@]}"; do
  IFS='|' read -r prefix dockerfile base <<< "$spec"
  echo "=== build notebook:${prefix}-${TAG} (FROM ${base}) ==="
  build_one "${prefix}-${TAG}" "$dockerfile" "$base"
done

echo "=== multi-env notebook matrix done ==="
