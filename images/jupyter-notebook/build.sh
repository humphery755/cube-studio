set -ex
TARGETARCH=${TARGETARCH:-amd64}
# L33-1：MULTI_ARCH=1 走 buildx 双架构（linux/amd64,linux/arm64，统一 tag 即 manifest）；
# 默认 MULTI_ARCH=0 保留原 amd64 单架构构建（tag 带 -amd64 后缀）
MULTI_ARCH=${MULTI_ARCH:-0}

hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
cd "$(dirname "$0")"

build_and_push() {
  local tag="$1"; shift
  if [ "$MULTI_ARCH" = 1 ]; then
    # 多架构产物无法 --load 到本地，必须推送
    if [ "${PUSH:-1}" != 1 ]; then
      echo "MULTI_ARCH=1 需要 PUSH=1（buildx 多架构输出只能推送）" >&2
      exit 1
    fi
    docker buildx build --platform linux/amd64,linux/arm64 \
      --network=host --allow=network.host -t "$tag" "$@" --push .
  else
    docker build --network=host -t "$tag" "$@" .
    if [ "${PUSH:-1}" = 1 ]; then
      docker push "$tag"
    fi
  fi
}

if [ "$MULTI_ARCH" = 1 ]; then
  cpu_conda_tag=$hubhost/notebook:jupyter-ubuntu-cpu-conda
  gpu_conda_tag=$hubhost/notebook:jupyter-ubuntu-gpu-conda
  gpu_conda_121_tag=$hubhost/notebook:jupyter-ubuntu-gpu-conda-12.1.0-cudnn8
  arch_args=()
else
  cpu_conda_tag=$hubhost/notebook:jupyter-ubuntu-cpu-conda-$TARGETARCH
  gpu_conda_tag=$hubhost/notebook:jupyter-ubuntu-gpu-conda-$TARGETARCH
  gpu_conda_121_tag=$hubhost/notebook:jupyter-ubuntu-gpu-conda-12.1.0-cudnn8-$TARGETARCH
  arch_args=(--build-arg TARGETARCH=$TARGETARCH)
fi

base_image=ubuntu:20.04
build_and_push $cpu_conda_tag --build-arg FROM_IMAGES=$base_image --build-arg PYTHONVERSION=3.9 --build-arg CONDAENV=python39 "${arch_args[@]}" -f Dockerfile-ubuntu-conda

base_image=nvidia/cuda:11.8.0-cudnn8-devel-ubuntu20.04
build_and_push $gpu_conda_tag --build-arg FROM_IMAGES=$base_image --build-arg PYTHONVERSION=3.9 --build-arg CONDAENV=python39 "${arch_args[@]}" --build-arg CUDAVERSION=cu118 -f Dockerfile-ubuntu-conda

base_image=nvidia/cuda:12.1.0-cudnn8-devel-ubuntu20.04
build_and_push $gpu_conda_121_tag --build-arg FROM_IMAGES=$base_image --build-arg PYTHONVERSION=3.9 --build-arg CONDAENV=python39 "${arch_args[@]}" --build-arg CUDAVERSION=cu121 -f Dockerfile-ubuntu-conda

# G4-6 可选档：Claude Code CLI（jupyter-conda-claude），叠加在 conda 档之上
build_and_push $hubhost/notebook:jupyter-conda-claude --build-arg BASE_IMAGE=$cpu_conda_tag -f Dockerfile-claude
