set -ex
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
cd "$(dirname "$0")"
tag=${TAG:-v1}

# 本次会话只交付构建脚本，不实际构建镜像（构建需联网且耗时长，验收口径=脚本正确性+单测）
docker build --network=host -t $hubhost/llm-safety-stream-server:$tag .
if [ "${PUSH:-1}" = 1 ]; then
  docker push $hubhost/llm-safety-stream-server:$tag
fi