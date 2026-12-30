#!/bin/bash
# 已交付算子镜像统一构建脚本（人工执行）
#
# 用法:
#   bash build-images.sh                    # 构建并推送全部 22 个算子镜像 + label-studio 转推
#   bash build-images.sh datax pytorch      # 只构建指定算子
#   bash build-images.sh --list             # 查看镜像清单
#   bash build-images.sh --no-push datax    # 只构建不推送
#   bash build-images.sh label-studio       # 上游 label-studio 官方镜像转推私有仓
#
# 环境变量:
#   BUILD_PROXY  构建期代理(默认 http://127.0.0.1:10086，拉 docker.io 基础镜像与
#                Dockerfile 内 wget github 需要;换机器执行时用 BUILD_PROXY= 置空禁用)
#   REGISTRY     目标仓库（兼容旧名；新惯例用 IMAGE_REGISTRY，二者都未设置时报错）
#
# 验收口径(重推/修复后必做，见 docs/测试用例/缺陷与待授权清单.md BUG-007):
#   docker rmi <镜像> && docker pull <镜像> && docker run --rm --entrypoint python <镜像> -c "<导入冒烟>"
#   只看 "Image is up to date" 不算数(只比 manifest 不重拉层)。
#
# 注意:
# - 除 label-studio-import 外，算子 Dockerfile 的 COPY 均以 job/ 前缀取源，
#   构建上下文必须是本目录(job-template 根)。
# - data-process 的 tag 是 20261215(历史版本钉版，种子引用此 tag)，nlp-process/paddleocr-vl 为 20261226，其余为 20261225。

set -uo pipefail
cd "$(dirname "$0")"

REGISTRY="${REGISTRY:-${IMAGE_REGISTRY:-}}"
if [ -z "$REGISTRY" ]; then
  echo "错误: 未设置镜像仓库前缀（REGISTRY 或 IMAGE_REGISTRY）" >&2
  exit 1
fi
PROXY="${BUILD_PROXY:-http://127.0.0.1:10086}"

# name:tag:context(. = job-template 根)
IMAGES=(
  "data-process:20261215:."
  "dataset:20261225:."
  "datax:20261225:."
  "deploy-service:20261225:."
  "horovod:20261225:."
  "hyperparameter-search-nni:20261225:."
  "label-studio-import:20261225:job/label-studio-import"
  "ml-process:20261225:."
  "model_convert:20261225:."
  "model_download:20261225:."
  "model_offline_predict:20261225:."
  "model_register:20261225:."
  "mxnet:20261225:."
  "nlp-process:20261226:."
  "paddle:20261225:."
  "paddleocr-vl:20261226:."
  "pytorch:20261225:."
  "spark:20261225:."
  "tf:20261225:."
  "tf_model_offline_predict:20261225:."
  "vision-process:20261225:."
  "volcano:20261225:."
)

PUSH=1
WANTS=()
for arg in "$@"; do
  case "$arg" in
    --list)
      for spec in "${IMAGES[@]}"; do echo "$REGISTRY/${spec%%:*}:$(echo "${spec#*:}" | cut -d: -f1)"; done
      echo "$REGISTRY/label-studio:latest (上游转推)"
      exit 0 ;;
    --no-push) PUSH=0 ;;
    *) WANTS+=("$arg") ;;
  esac
done

build_one() {
  local name="${1%%:*}" rest="${1#*:}" tag ctx full
  tag="${rest%%:*}"; ctx="${rest#*:}"
  full="$REGISTRY/$name:$tag"
  echo "=== build $full (context: $ctx) ==="
  local proxy_args=()
  [ -n "$PROXY" ] && proxy_args=(--build-arg HTTP_PROXY="$PROXY" --build-arg HTTPS_PROXY="$PROXY")
  if docker build --network=host "${proxy_args[@]}" --build-arg IMAGE_REGISTRY="$REGISTRY" -t "$full" -f "job/$name/Dockerfile" "$ctx"; then
    if [ "$PUSH" = 1 ]; then
      docker push "$full" && echo "PUSHED $full" || echo "BROKEN $full (push failed)"
    else
      echo "BUILT $full (no push)"
    fi
  else
    echo "BROKEN $full (build failed)"
  fi
}

label_studio() {
  local full="$REGISTRY/label-studio:latest"
  echo "=== repush $full (upstream heartexlabs/label-studio) ==="
  if [ "$PUSH" = 1 ]; then
    docker pull heartexlabs/label-studio:latest \
      && docker tag heartexlabs/label-studio:latest "$full" \
      && docker push "$full" \
      && echo "PUSHED $full" \
      || echo "BROKEN $full"
  else
    echo "skip label-studio (no-push)"
  fi
}

matched=0
for spec in "${IMAGES[@]}"; do
  if [ "${#WANTS[@]}" -eq 0 ]; then
    build_one "$spec"; matched=1
  else
    for w in "${WANTS[@]}"; do
      if [ "$w" = "${spec%%:*}" ]; then build_one "$spec"; matched=1; fi
    done
  fi
done

if [ "${#WANTS[@]}" -eq 0 ] || printf '%s\n' "${WANTS[@]}" | grep -qx label-studio; then
  label_studio; matched=1
fi

[ "$matched" = 1 ] || { echo "未知算子: ${WANTS[*]}"; echo "可用 --list 查看清单"; exit 1; }
echo "=== done ==="
