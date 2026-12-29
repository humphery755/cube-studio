set -ex
TARGETARCH=amd64

hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
cd "$(dirname "$0")"

base_image=ubuntu:20.04
docker build --network=host -t $hubhost/notebook:jupyter-ubuntu-cpu-conda-$TARGETARCH --build-arg FROM_IMAGES=$base_image --build-arg PYTHONVERSION=3.9 --build-arg CONDAENV=python39 --build-arg TARGETARCH=$TARGETARCH -f Dockerfile-ubuntu-conda .
if [ "${PUSH:-1}" = 1 ]; then
  docker push $hubhost/notebook:jupyter-ubuntu-cpu-conda-$TARGETARCH
fi

base_image=nvidia/cuda:11.8.0-cudnn8-devel-ubuntu20.04
docker build --network=host -t $hubhost/notebook:jupyter-ubuntu-gpu-conda-$TARGETARCH --build-arg FROM_IMAGES=$base_image --build-arg PYTHONVERSION=3.9 --build-arg CONDAENV=python39 --build-arg TARGETARCH=$TARGETARCH --build-arg CUDAVERSION=cu118 -f Dockerfile-ubuntu-conda .
if [ "${PUSH:-1}" = 1 ]; then
  docker push $hubhost/notebook:jupyter-ubuntu-gpu-conda-$TARGETARCH
fi

base_image=nvidia/cuda:12.1.0-cudnn8-devel-ubuntu20.04
docker build --network=host -t $hubhost/notebook:jupyter-ubuntu-gpu-conda-12.1.0-cudnn8-$TARGETARCH --build-arg FROM_IMAGES=$base_image --build-arg PYTHONVERSION=3.9 --build-arg CONDAENV=python39 --build-arg TARGETARCH=$TARGETARCH --build-arg CUDAVERSION=cu121 -f Dockerfile-ubuntu-conda .
if [ "${PUSH:-1}" = 1 ]; then
  docker push $hubhost/notebook:jupyter-ubuntu-gpu-conda-12.1.0-cudnn8-$TARGETARCH
fi

# G4-6 可选档：Claude Code CLI（jupyter-conda-claude），叠加在 conda 档之上
docker build --network=host -t $hubhost/notebook:jupyter-conda-claude --build-arg BASE_IMAGE=$hubhost/notebook:jupyter-ubuntu-cpu-conda-$TARGETARCH -f Dockerfile-claude .
if [ "${PUSH:-1}" = 1 ]; then
  docker push $hubhost/notebook:jupyter-conda-claude
fi


