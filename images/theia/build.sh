set -ex

# 与 serving 族一致的参数化约定：HUBHOST=目标仓库，PUSH=1 推送/0 只构建
# theia 族有依赖顺序：cpu-theia(基础) → 其余四档（base 档叠加在其上）
hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}
cd "$(dirname "$0")"

# 基础档：theia-python（node 底座，其余档的 FROM）
docker build --network=host -t $hubhost/theia-python -f Dockerfile-cpu-theia .

docker build --network=host -t $hubhost/notebook:vscode-ubuntu-node-base -f Dockerfile-node-base .
docker build --network=host -t $hubhost/notebook:vscode-ubuntu-gpu-theia -f Dockerfile-gpu-theia .
docker build --network=host -t $hubhost/notebook:vscode-ubuntu-cpu-base -f Dockerfile-cpu-base .
docker build --network=host -t $hubhost/notebook:vscode-ubuntu-gpu-base -f Dockerfile-gpu-base .

if [ "${PUSH:-1}" = 1 ]; then
  docker push $hubhost/theia-python
  docker push $hubhost/notebook:vscode-ubuntu-node-base
  docker push $hubhost/notebook:vscode-ubuntu-gpu-theia
  docker push $hubhost/notebook:vscode-ubuntu-cpu-base
  docker push $hubhost/notebook:vscode-ubuntu-gpu-base
fi
