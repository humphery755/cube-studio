#!/usr/bin/env bash
set -ex

# DOC-10 品牌化前端镜像一键构建脚本
# 约定同其他 build.sh：HUBHOST=目标仓库，PUSH=1 推送/0 只构建，BASE_IMAGE=未品牌化前端基础镜像。
# L33-1：MULTI_ARCH=1（默认，同官方文档）走 buildx 构建 linux/amd64,linux/arm64 并推送；
#         MULTI_ARCH=0 走本地单架构 docker build。
# 使用步骤（官方文档《更换Logo与水印》）：
#   1. 替换 dev/common/logo.png、logo.svg（及 logo.ico）为自有品牌素材
#   2. 按需改 TARGET_IMAGE / TAG（品牌文案替换在 Dockerfile 内）
#   3. bash dev/common/build.sh
#   4. 将 k8s infra 命名空间 kubeflow-dashboard-frontend Deployment 镜像改为 TARGET_IMAGE
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
cd "$(dirname "$0")"
base_image=${BASE_IMAGE:-$hubhost/kubeflow-dashboard-frontend:2026.09.01}
target_image=${TARGET_IMAGE:-$hubhost/kubeflow-dashboard-frontend-enterprise:${TAG:-common}}
platforms=${PLATFORMS:-linux/amd64,linux/arm64}
MULTI_ARCH=${MULTI_ARCH:-1}

if [ "$MULTI_ARCH" = 1 ]; then
  if [ "${PUSH:-1}" != 1 ]; then
    echo "MULTI_ARCH=1 需要 PUSH=1（buildx 多架构输出只能推送）" >&2
    exit 1
  fi
  docker buildx build --platform "$platforms" --network=host --allow=network.host \
    -t "$target_image" --build-arg BASE_IMAGE="$base_image" -f Dockerfile . --push
else
  docker build --network=host -t "$target_image" --build-arg BASE_IMAGE="$base_image" -f Dockerfile .
  if [ "${PUSH:-1}" = 1 ]; then
    docker push "$target_image"
  fi
fi
