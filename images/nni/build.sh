set -ex

# 与 serving 族一致的参数化约定：HUBHOST=目标仓库，PUSH=1 推送/0 只构建
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
cd "$(dirname "$0")"

docker build --network=host -t $hubhost/nni:20250601 --build-arg TARGETARCH=amd64 .

if [ "${PUSH:-1}" = 1 ]; then
  docker push $hubhost/nni:20250601
fi
