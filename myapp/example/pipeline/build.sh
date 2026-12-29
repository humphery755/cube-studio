set -ex

# 与 serving 族一致的参数化约定：HUBHOST=目标仓库，PUSH=1 推送/0 只构建
# 各示例镜像的构建命令取自各自 Dockerfile 头注释（tag 与 FROM 一致）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
cd "$(dirname "$0")"

docker build --network=host -t $hubhost/colossalai:cuda-11.3-rdma-python3.9-pytorch1.12-colossalai-0.3.1 colossalai
docker build --network=host -t $hubhost/kaldi:gpu-ubuntu18.04-cuda10.0-2023-05-08 kaldi

if [ "${PUSH:-1}" = 1 ]; then
  docker push $hubhost/colossalai:cuda-11.3-rdma-python3.9-pytorch1.12-colossalai-0.3.1
  docker push $hubhost/kaldi:gpu-ubuntu18.04-cuda10.0-2023-05-08
fi
