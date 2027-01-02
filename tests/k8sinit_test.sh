#!/usr/bin/env bash
# k8sinit.sh 的行为测试：用假 kubectl 记录调用序列，不碰真实集群、不改动仓库。
# 用法：bash tests/k8sinit_test.sh

set -uo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
K8SINIT="$ROOT/install/kubernetes/k8sinit.sh"
TMP_ROOT=$(mktemp -d)
FAKE_BIN="$TMP_ROOT/bin"
FAKE_KUBECTL_LOG="$TMP_ROOT/kubectl.log"
mkdir -p "$FAKE_BIN"
export FAKE_KUBECTL_LOG

trap 'rm -rf "$TMP_ROOT"' EXIT

PASS=0
FAIL=0
SKIP=0

ok()   { PASS=$((PASS + 1)); printf 'ok   %s\n' "$1"; }
bad()  { FAIL=$((FAIL + 1)); printf 'FAIL %s\n     %s\n' "$1" "$2"; }
skip() { SKIP=$((SKIP + 1)); printf 'SKIP %s（%s）\n' "$1" "$2"; }

# 假 kubectl：把调用参数与 stdin 追加到日志，便于断言；不产生任何副作用。
cat > "$FAKE_BIN/kubectl" <<'EOF'
#!/usr/bin/env bash
{
  printf '### kubectl %s\n' "$*"
  if [ ! -t 0 ]; then
    cat
    printf '### end\n'
  fi
} >> "$FAKE_KUBECTL_LOG"
case "$*" in
  *InternalIP*) echo "10.0.0.5" ;;
  *nvidia*)
    if [ -n "${FAKE_KUBECTL_GPU:-}" ]; then
      printf '%s\n' "$FAKE_KUBECTL_GPU"
    fi
    ;;
  *status.images*) printf '%s\n' "${FAKE_KUBECTL_IMAGES:-docker.io/rancher/local-path-provisioner@sha256:fake}" ;;
  *status.phase*)
    if [ -n "${FAKE_KUBECTL_FAIL_POD:-}" ] && [[ "$*" == *"$FAKE_KUBECTL_FAIL_POD"* ]]; then
      echo Failed
    else
      echo "${FAKE_KUBECTL_POD_PHASE:-Succeeded}"
    fi
    ;;
  *metadata.name*) printf '%s\n' ${FAKE_KUBECTL_NODES:-node-1} ;;
esac
if [ -n "${FAKE_KUBECTL_FAIL:-}" ] && [[ "$*" == *"$FAKE_KUBECTL_FAIL"* ]]; then
  echo "${FAKE_KUBECTL_FAIL_MSG:-error: simulated failure: $*}" >&2
  exit 1
fi
exit 0
EOF
chmod +x "$FAKE_BIN/kubectl"

KUBECONFIG_FILE="$TMP_ROOT/kc"
echo "apiVersion: v1" > "$KUBECONFIG_FILE"
DOCKER_CONFIG_FILE="$TMP_ROOT/docker-config.json"
echo '{"auths":{}}' > "$DOCKER_CONFIG_FILE"

# 未显式给路径时，脚本应取仓库 .env.local 的 WORKSPACE_HOST_PATH；没有该键则用上游默认
DEFAULT_WS="/data/k8s/kubeflow/pipeline/workspace"
if [ -f "$ROOT/.env.local" ] && grep -q '^WORKSPACE_HOST_PATH=' "$ROOT/.env.local"; then
  EXPECTED_WS=$(grep '^WORKSPACE_HOST_PATH=' "$ROOT/.env.local" | tail -n 1 | cut -d= -f2-)
else
  EXPECTED_WS="$DEFAULT_WS"
fi

OUT=""
CODE=0

# run_k8sinit [--fail <匹配串>] [--fail-msg <失败输出>] [--gpu <节点 GPU 行>] [--nodes "<节点名...>"]
#             [--images <节点镜像行>] [--pod-phase <Succeeded|Failed>] [--fail-pod <pod 名>]
#             [--env KEY=VAL]... -- <脚本参数...>
run_k8sinit() {
  local fail="" fail_msg="" gpu="" nodes="" images="" pod_phase="" fail_pod="" args=() envs=()
  while [ $# -gt 0 ]; do
    case "$1" in
      --fail) fail="$2"; shift 2 ;;
      --fail-msg) fail_msg="$2"; shift 2 ;;
      --gpu) gpu="$2"; shift 2 ;;
      --nodes) nodes="$2"; shift 2 ;;
      --images) images="$2"; shift 2 ;;
      --pod-phase) pod_phase="$2"; shift 2 ;;
      --fail-pod) fail_pod="$2"; shift 2 ;;
      --env) envs+=("$2"); shift 2 ;;
      --) shift; args=("$@"); break ;;
      *) args+=("$1"); shift ;;
    esac
  done
  : > "$FAKE_KUBECTL_LOG"
  OUT=$(env -u WORKSPACE_HOST_PATH -u S3_ENDPOINT -u S3_BUCKET -u S3_REGION -u S3_ACCESS_KEY -u S3_SECRET_KEY \
        S3_ENDPOINT=http://s3.test:9000 S3_BUCKET=test-bucket S3_REGION=test-region \
        S3_ACCESS_KEY=test-ak S3_SECRET_KEY=test-sk \
        PATH="$FAKE_BIN:$PATH" FAKE_KUBECTL_FAIL="$fail" FAKE_KUBECTL_FAIL_MSG="$fail_msg" \
        FAKE_KUBECTL_GPU="$gpu" FAKE_KUBECTL_NODES="$nodes" FAKE_KUBECTL_IMAGES="$images" \
        FAKE_KUBECTL_POD_PHASE="$pod_phase" FAKE_KUBECTL_FAIL_POD="$fail_pod" \
        "${envs[@]}" bash "$K8SINIT" "${args[@]}" </dev/null 2>&1)
  CODE=$?
}

log_has() { grep -qF -- "$1" "$FAKE_KUBECTL_LOG"; }
log_lacks() { ! grep -qF -- "$1" "$FAKE_KUBECTL_LOG"; }
log_line() { grep -nF -- "$1" "$FAKE_KUBECTL_LOG" | head -n 1 | cut -d: -f1; }

# block_has <命令片段> <stdin 内容片段1> [内容片段2]：某次 kubectl 调用的 stdin 同时含指定内容
block_has() {
  awk -v cmd="$1" -v p1="$2" -v p2="${3:-}" '
    function flush() {
      if (inblock && index(buf, p1) > 0 && (p2 == "" || index(buf, p2) > 0)) found = 1
      buf = ""
    }
    /^### kubectl / { flush(); inblock = index($0, cmd) > 0; next }
    /^### end$/ { flush(); inblock = 0; next }
    inblock { buf = buf $0 "\n" }
    END { flush(); exit (found ? 0 : 1) }
  ' "$FAKE_KUBECTL_LOG"
}

# expect_code <用例名> <期望退出码> [输出里必须出现的文字]
expect_code() {
  if [ "$CODE" -ne "$2" ]; then
    bad "$1" "期望退出码 $2，实际 $CODE；输出：$OUT"
  elif [ -n "${3:-}" ] && [[ "$OUT" != *"$3"* ]]; then
    bad "$1" "输出里没有「$3」；输出：$OUT"
  else
    ok "$1"
  fi
}

STD_INSTALL=(install --kubeconfig "$KUBECONFIG_FILE" --registry-server registry.example.com
             --registry-user u --registry-password p)

# ---------------- 参数校验 ----------------

run_k8sinit -- --help
expect_code "--help 退出 0 并打印用法" 0 "k8sinit.sh install"

if [[ "$OUT" == *"--gateway-nodeport"* && "$OUT" == *"--docker-config"* \
      && "$OUT" == *"--workspace-host-path"* && "$OUT" == *"--probe-image"* && "$OUT" == *"--yes"* \
      && "$OUT" == *"--extra-pull-secret"* ]]; then
  ok "--help 列出全部选项"
else
  bad "--help 列出全部选项" "输出：$OUT"
fi

run_k8sinit -- install
expect_code "install 缺 --kubeconfig 报错" 1 "--kubeconfig"

run_k8sinit -- install --kubeconfig "$TMP_ROOT/no-such-kubeconfig"
expect_code "install kubeconfig 文件不存在报错" 1 "--kubeconfig"

run_k8sinit -- install --kubeconfig "$KUBECONFIG_FILE"
expect_code "install 缺镜像仓库凭据报错" 1 "--docker-config"

run_k8sinit -- install --kubeconfig "$KUBECONFIG_FILE" --registry-server registry.example.com
expect_code "install 只给 --registry-server 缺用户名密码报错" 1 "--registry-user"

run_k8sinit -- install --kubeconfig "$KUBECONFIG_FILE" --bogus-flag
expect_code "install 未知参数报错" 1 "未知参数"

run_k8sinit -- install --kubeconfig "$KUBECONFIG_FILE" --registry-server registry.example.com \
  --registry-user u --registry-password p --extra-pull-secret noseparator
expect_code "--extra-pull-secret 缺 = 号报错" 1 "--extra-pull-secret"

run_k8sinit -- install --kubeconfig "$KUBECONFIG_FILE" --registry-server registry.example.com \
  --registry-user u --registry-password p --extra-pull-secret Bad_Name=registry.example.com
expect_code "--extra-pull-secret secret 名不合法报错" 1 "secret 名不合法"

run_k8sinit -- uninstall --kubeconfig "$KUBECONFIG_FILE"
expect_code "uninstall 未确认（非交互）报错" 1 "--yes"
if log_lacks "delete"; then ok "uninstall 未确认时不执行任何 delete"; else bad "uninstall 未确认时不执行任何 delete" "日志：$(cat "$FAKE_KUBECTL_LOG")"; fi

# ---------------- install ----------------

run_k8sinit -- "${STD_INSTALL[@]}"
expect_code "install 正常路径退出 0" 0

# NodePort 范围预检：平台 kubeflow-gateway-8080 固定用 nodePort 8080，应用 istio 前先探测
if log_has "kubectl --kubeconfig $KUBECONFIG_FILE -n default create service nodeport k8sinit-nodeport-check --tcp=8080:8080 --node-port=8080 --dry-run=server -o name"; then
  ok "install 用 server dry-run 探测集群 NodePort 范围包含 8080"
else
  bad "install 用 server dry-run 探测集群 NodePort 范围包含 8080" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -10)"
fi
np_line=$(log_line "create service nodeport k8sinit-nodeport-check")
crd_line=$(log_line "kind: CustomResourceDefinition")
if [ -n "$np_line" ] && [ -n "$crd_line" ] && [ "$np_line" -lt "$crd_line" ]; then
  ok "NodePort 范围预检先于 istio CRD 应用"
else
  bad "NodePort 范围预检先于 istio CRD 应用" "预检行=$np_line，CRD 行=$crd_line"
fi

if log_has "kubectl --kubeconfig $KUBECONFIG_FILE label node --all cpu=true train=true notebook=true service=true org=public istio=true kubeflow=true --overwrite"; then
  ok "install 给全部节点打平台必需 label"
else
  bad "install 给全部节点打平台必需 label" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -20)"
fi

for ns in pipeline automl jupyter service aihub kubeflow istio-system; do
  if block_has "apply -f -" "kind: Namespace" "name: $ns"; then
    ok "install 创建命名空间 $ns"
  else
    bad "install 创建命名空间 $ns" "日志：$(cat "$FAKE_KUBECTL_LOG" | head -40)"
  fi
done

# 共享 workspace：每业务 ns 一个静态 hostPath PV + 绑定它的 PVC，全部指向同一宿主机目录
for ns in pipeline automl jupyter service aihub; do
  if block_has "apply -f -" "kind: PersistentVolume" "name: ${ns}-kubeflow-user-workspace" \
     && block_has "apply -f -" "hostPath:" "path: $EXPECTED_WS" \
     && block_has "apply -f -" "ReadWriteMany" "persistentVolumeReclaimPolicy: Retain" \
     && block_has "apply -f -" "kind: PersistentVolumeClaim" "name: kubeflow-user-workspace" \
     && block_has "apply -f -" "volumeName: ${ns}-kubeflow-user-workspace" "namespace: $ns" \
     && block_has "apply -f -" 'storageClassName: ""' "name: ${ns}-kubeflow-user-workspace"; then
    ok "install 在 $ns 建共享 workspace 静态 PV/PVC（hostPath $EXPECTED_WS，RWX，Retain）"
  else
    bad "install 在 $ns 建共享 workspace 静态 PV/PVC（hostPath $EXPECTED_WS，RWX，Retain）" "日志：$(cat "$FAKE_KUBECTL_LOG" | head -80)"
  fi
done

# 对象存储：业务 ns 建 s3-cred secret；Argo artifactRepository 配为环境/.env.local 的 s3
if block_has "apply -f -" "name: s3-cred" "namespace: pipeline" \
   && block_has "apply -f -" "name: s3-cred" 'accesskey: "test-ak"' \
   && log_has "patch configmap workflow-controller-configmap" \
   && log_has "endpoint: s3.test:9000" \
   && log_has "bucket: test-bucket" \
   && log_has "region: test-region" \
   && log_has "insecure: true"; then
  ok "install 建 s3-cred secret 并按 S3_* 配置 Argo artifactRepository"
else
  bad "install 建 s3-cred secret 并按 S3_* 配置 Argo artifactRepository" "日志：$(cat "$FAKE_KUBECTL_LOG" | head -80)"
fi

# 节点探测：先确认每个节点上 workspace 目录存在，再建 PV
if block_has "apply -f -" "kind: Pod" "nodeName: node-1" \
   && block_has "apply -f -" "image: docker.io/rancher/local-path-provisioner@sha256:fake" \
   && block_has "apply -f -" "type: Directory" "path: $EXPECTED_WS" \
   && log_has "get pod k8sinit-ws-probe-1 -o jsonpath={.status.phase}" \
   && log_has "delete pod -l app=k8sinit-workspace-probe --ignore-not-found"; then
  ok "install 用节点自带镜像探测 workspace 目录，结束后清理探测 pod"
else
  bad "install 用节点自带镜像探测 workspace 目录，结束后清理探测 pod" "日志：$(cat "$FAKE_KUBECTL_LOG" | head -80)"
fi

pod_line=$(log_line "kind: Pod")
pv_line=$(log_line "kind: PersistentVolume")
ns_line=$(log_line "kind: Namespace")
if [ -n "$ns_line" ] && [ -n "$pod_line" ] && [ -n "$pv_line" ] && [ "$ns_line" -lt "$pod_line" ] && [ "$pod_line" -lt "$pv_line" ]; then
  ok "install 先建命名空间、再探测节点、探测通过后才建 PV"
else
  bad "install 先建命名空间、再探测节点、探测通过后才建 PV" "命名空间行=$ns_line，探测行=$pod_line，PV 行=$pv_line"
fi

for ns in pipeline automl jupyter service aihub kubeflow; do
  if log_has "create secret docker-registry hubsecret --docker-server=registry.example.com --docker-username=u --docker-password=p -n $ns"; then
    ok "install 在 $ns 建拉取 secret"
  else
    bad "install 在 $ns 建拉取 secret" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -40)"
  fi
done

for f in install/kubernetes/sa-rbac.yaml install/kubernetes/kubeflow/sa-rbac.yaml install/kubernetes/argo/pipeline-runner-rolebinding.yaml; do
  if log_has "apply -f $ROOT/$f"; then ok "install 应用 $f"; else bad "install 应用 $f" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -60)"; fi
done

if block_has "apply -f -" "kind: CustomResourceDefinition" \
   && ! block_has "apply -f -" "kind: CustomResourceDefinition" "name: istio-ingressgateway" \
   && block_has "apply -f -" "name: istio-ingressgateway" \
   && log_has "wait --for=condition=established crd/envoyfilters.networking.istio.io"; then
  ok "install 先单独应用 istio CRD 并等 established，再应用其余对象"
else
  bad "install 先单独应用 istio CRD 并等 established，再应用其余对象" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -60)"
fi

if block_has "apply -f -" "nodePort: 30080" && block_has "apply -f -" "nodePort: 8080" && ! grep -qx '      nodePort: 80' "$FAKE_KUBECTL_LOG"; then
  ok "install 把 istio 网关默认 nodePort 改为 30080（8080 保持不动）"
else
  bad "install 把 istio 网关默认 nodePort 改为 30080（8080 保持不动）" "nodePort 行：$(grep -n 'nodePort' "$FAKE_KUBECTL_LOG" | head)"
fi

for f in install/kubernetes/gateway.yaml install/kubernetes/argo/install-3.4.3-all.yaml install/kubernetes/volcano/volcano-development.yaml install/kubernetes/spark/install.yaml install/kubernetes/paddle/crd.yaml install/kubernetes/paddle/operator.yaml; do
  if log_has "apply -f $ROOT/$f"; then
    ok "install 应用 $f"
  else
    bad "install 应用 $f" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -60)"
  fi
done

if log_has "apply -k $ROOT/install/kubernetes/kubeflow/train-operator/manifests/overlays/standalone"; then
  ok "install 应用 train-operator（kustomize）"
else
  bad "install 应用 train-operator（kustomize）" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -60)"
fi

for d in "istio-system deploy/istiod" "istio-system deploy/istio-ingressgateway" "kubeflow deploy/workflow-controller"; do
  ns=${d%% *}; dep=${d#* }
  if log_has "-n $ns rollout status $dep"; then ok "install 等待 $ns/$dep 就绪"; else bad "install 等待 $ns/$dep 就绪" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -80)"; fi
done

rbac_line=$(log_line "apply -f $ROOT/install/kubernetes/sa-rbac.yaml")
if [ -n "$ns_line" ] && [ -n "$rbac_line" ] && [ "$ns_line" -lt "$rbac_line" ]; then
  ok "install 先建命名空间再应用 RBAC"
else
  bad "install 先建命名空间再应用 RBAC" "命名空间行=$ns_line，RBAC 行=$rbac_line"
fi

if [[ "$OUT" == *"http://10.0.0.5:30080"* ]]; then
  ok "install 输出集群入口地址"
else
  bad "install 输出集群入口地址" "输出：$OUT"
fi

# workspace 宿主机目录存在但当前用户不可写 → install 提前报错并给出 chown 修复命令
if [ "$(id -u)" = 0 ]; then
  skip "workspace 宿主机目录不可写时预检报错" "root 下 chmod 555 目录仍可写，无法构造不可写场景"
else
  RO_WS="$TMP_ROOT/ro-ws"
  mkdir -p "$RO_WS"
  chmod 555 "$RO_WS"
  run_k8sinit -- "${STD_INSTALL[@]}" --workspace-host-path "$RO_WS"
  expect_code "workspace 宿主机目录不可写时预检报错" 1 "不可写"
  chmod 755 "$RO_WS"
fi

# workspace 路径来源：--workspace-host-path > 环境变量 WORKSPACE_HOST_PATH > 仓库 .env.local > 上游默认
run_k8sinit --env WORKSPACE_HOST_PATH=/srv/shared/ws -- "${STD_INSTALL[@]}"
if block_has "apply -f -" "hostPath:" "path: /srv/shared/ws"; then
  ok "workspace 路径取环境变量 WORKSPACE_HOST_PATH"
else
  bad "workspace 路径取环境变量 WORKSPACE_HOST_PATH" "日志：$(grep -n 'path:' "$FAKE_KUBECTL_LOG" | head)"
fi

run_k8sinit --env WORKSPACE_HOST_PATH=/srv/shared/ws -- "${STD_INSTALL[@]}" --workspace-host-path /opt/ws
if block_has "apply -f -" "hostPath:" "path: /opt/ws" && log_lacks "path: /srv/shared/ws"; then
  ok "--workspace-host-path 优先于环境变量"
else
  bad "--workspace-host-path 优先于环境变量" "日志：$(grep -n 'path:' "$FAKE_KUBECTL_LOG" | head)"
fi

# 多节点：各节点必须看到同一棵目录树（第一个节点放标记，其余节点必须能找到，末节点清理）
run_k8sinit --nodes "node-1 node-2 node-3" -- "${STD_INSTALL[@]}"
expect_code "多节点同一棵目录树时退出 0" 0
if block_has "apply -f -" "nodeName: node-1" 'touch /ws/.k8sinit-workspace-probe' \
   && block_has "apply -f -" "nodeName: node-2" 'test -f /ws/.k8sinit-workspace-probe' \
   && block_has "apply -f -" "nodeName: node-3" 'rm -f /ws/.k8sinit-workspace-probe'; then
  ok "多节点用标记文件验证同一棵目录树并在末节点清理"
else
  bad "多节点用标记文件验证同一棵目录树并在末节点清理" "日志：$(cat "$FAKE_KUBECTL_LOG" | head -80)"
fi

run_k8sinit --nodes "node-1 node-2" --fail-pod k8sinit-ws-probe-2 -- "${STD_INSTALL[@]}"
if [ "$CODE" -ne 0 ] && [[ "$OUT" == *"node-2"* ]] && [[ "$OUT" == *"不是同一份"* ]] && log_lacks "kind: PersistentVolume"; then
  ok "节点看到不同目录树时失败并点名节点，不建 PV"
else
  bad "节点看到不同目录树时失败并点名节点，不建 PV" "退出码=$CODE；输出：$OUT"
fi

run_k8sinit --pod-phase Failed -- "${STD_INSTALL[@]}"
if [ "$CODE" -ne 0 ] && [[ "$OUT" == *"node-1"* ]] && log_lacks "kind: PersistentVolume"; then
  ok "节点 workspace 目录不可用时失败，不建 PV"
else
  bad "节点 workspace 目录不可用时失败，不建 PV" "退出码=$CODE；输出：$OUT"
fi

run_k8sinit --images "docker.io/rancher/mirrored-pause@sha256:x" -- "${STD_INSTALL[@]}"
expect_code "节点没有可用的探测镜像时报错" 1 "--probe-image"

run_k8sinit --images "docker.io/rancher/mirrored-pause@sha256:x" -- "${STD_INSTALL[@]}" --probe-image busybox:1.36
expect_code "指定 --probe-image 后退出 0" 0
if block_has "apply -f -" "kind: Pod" "image: busybox:1.36"; then
  ok "探测 pod 使用 --probe-image 指定的镜像"
else
  bad "探测 pod 使用 --probe-image 指定的镜像" "日志：$(cat "$FAKE_KUBECTL_LOG" | head -40)"
fi

# GPU 节点补 gpu=true
run_k8sinit --gpu $'gpu-node-1 1\ncpu-node-1 ' -- "${STD_INSTALL[@]}"
if log_has "label node gpu-node-1 gpu=true --overwrite"; then
  ok "install 给带 GPU 的节点打 gpu=true"
else
  bad "install 给带 GPU 的节点打 gpu=true" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -80)"
fi

# --docker-config 方式
run_k8sinit -- install --kubeconfig "$KUBECONFIG_FILE" --docker-config "$DOCKER_CONFIG_FILE"
expect_code "install --docker-config 正常路径退出 0" 0
if log_has "create secret generic hubsecret --type=kubernetes.io/dockerconfigjson --from-file=.dockerconfigjson=$DOCKER_CONFIG_FILE -n pipeline"; then
  ok "install --docker-config 生成 dockerconfigjson secret"
else
  bad "install --docker-config 生成 dockerconfigjson secret" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -80)"
fi

# 平台可登记多个镜像仓库（repository.hubsecret 如 registry-example-com）：--extra-pull-secret 用凭据在各 ns 建同名 secret
run_k8sinit -- "${STD_INSTALL[@]}" --extra-pull-secret registry-example-com=registry.example.com
expect_code "install 带 --extra-pull-secret 退出 0" 0
for ns in pipeline automl jupyter service aihub kubeflow; do
  if log_has "create secret docker-registry registry-example-com --docker-server=registry.example.com --docker-username=u --docker-password=p -n $ns"; then
    ok "install 在 $ns 建额外仓库 secret registry-example-com"
  else
    bad "install 在 $ns 建额外仓库 secret registry-example-com" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -40)"
  fi
done

# docker-config 分支：从 config.json 该仓库的 auth 提取用户名密码
DOCKER_CONFIG_CRED_FILE="$TMP_ROOT/docker-config-cred.json"
printf '{"auths":{"registry.example.com":{"auth":"%s"}}}' "$(printf 'tuser:tpass' | base64)" > "$DOCKER_CONFIG_CRED_FILE"
run_k8sinit -- install --kubeconfig "$KUBECONFIG_FILE" --docker-config "$DOCKER_CONFIG_CRED_FILE" \
  --extra-pull-secret registry-example-com=registry.example.com
expect_code "install 用 --docker-config 解析额外仓库凭据退出 0" 0
if log_has "create secret docker-registry registry-example-com --docker-server=registry.example.com --docker-username=tuser --docker-password=tpass -n pipeline"; then
  ok "额外仓库 secret 从 docker config 的 auth 提取用户名密码"
else
  bad "额外仓库 secret 从 docker config 的 auth 提取用户名密码" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -40)"
fi

run_k8sinit -- install --kubeconfig "$KUBECONFIG_FILE" --docker-config "$DOCKER_CONFIG_FILE" \
  --extra-pull-secret registry-example-com=registry.example.com
expect_code "docker config 中没有该仓库凭据时报错" 1 "没有仓库 registry.example.com"

# 自定义网关端口 / org / secret 名
run_k8sinit -- "${STD_INSTALL[@]}" --gateway-nodeport 80 --org gpu-a --secret-name my-secret
expect_code "install 自定义选项退出 0" 0
if log_lacks "nodePort: 30080" && grep -qx '      nodePort: 80' "$FAKE_KUBECTL_LOG" \
   && block_has "apply -f -" "kind: CustomResourceDefinition"; then
  ok "--gateway-nodeport 80 保留原清单 nodePort（CRD 与对象仍分两批应用）"
else
  bad "--gateway-nodeport 80 保留原清单 nodePort（CRD 与对象仍分两批应用）" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -40)"
fi
if log_has "org=gpu-a" && log_has "create secret docker-registry my-secret"; then
  ok "自定义 org 与 secret 名生效"
else
  bad "自定义 org 与 secret 名生效" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -30)"
fi

# 结尾校验：平台 CRD_INFO 依赖的 CRD 与网关对象必须存在
run_k8sinit -- "${STD_INSTALL[@]}"
expect_code "install 结尾校验通过退出 0" 0
for crd in workflows.argoproj.io virtualservices.networking.istio.io gateways.networking.istio.io \
           tfjobs.kubeflow.org pytorchjobs.kubeflow.org mpijobs.kubeflow.org mxjobs.kubeflow.org \
           xgboostjobs.kubeflow.org paddlejobs.kubeflow.org jobs.batch.volcano.sh \
           sparkapplications.sparkoperator.k8s.io; do
  if log_has "get crd $crd"; then ok "install 校验 CRD $crd"; else bad "install 校验 CRD $crd" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | tail -20)"; fi
done
if log_has "-n kubeflow get gateway kubeflow-gateway"; then
  ok "install 校验网关对象 kubeflow/kubeflow-gateway"
else
  bad "install 校验网关对象 kubeflow/kubeflow-gateway" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | tail -20)"
fi

run_k8sinit --fail "get crd tfjobs.kubeflow.org" -- "${STD_INSTALL[@]}"
expect_code "平台依赖的 CRD 缺失时 install 失败" 1 "tfjobs.kubeflow.org"

run_k8sinit --fail "get gateway kubeflow-gateway" -- "${STD_INSTALL[@]}"
expect_code "网关对象缺失时 install 失败" 1 "kubeflow-gateway"

# 选项缺值（含空串）报错
run_k8sinit -- install --kubeconfig "" --registry-server r --registry-user u --registry-password p
expect_code "选项取值为空串报错" 1 "缺少取值"

run_k8sinit -- install --kubeconfig
expect_code "选项缺取值报错" 1 "缺少取值"

# NodePort 范围预检的失败分支
run_k8sinit --fail "create service nodeport k8sinit-nodeport-check" \
  --fail-msg 'The Service "k8sinit-nodeport-check" is invalid: spec.ports[0].nodePort: Invalid value: 8080: provided port is not in the valid range. The range of valid ports is 30000-32767' \
  -- "${STD_INSTALL[@]}"
if [ "$CODE" -ne 0 ] && [[ "$OUT" == *"未包含 8080"* ]] && [[ "$OUT" == *"--service-node-port-range"* ]] \
   && log_lacks "kind: CustomResourceDefinition"; then
  ok "NodePort 范围不含 8080 时提前失败并提示改法，不应用 istio"
else
  bad "NodePort 范围不含 8080 时提前失败并提示改法，不应用 istio" "退出码=$CODE；输出：$OUT"
fi

run_k8sinit --fail "create service nodeport k8sinit-nodeport-check" \
  --fail-msg 'The Service "k8sinit-nodeport-check" is invalid: spec.ports[0].nodePort: Invalid value: 8080: provided port is already allocated' \
  -- "${STD_INSTALL[@]}"
expect_code "nodePort 8080 已占用视为范围合法（重跑接入）" 0

run_k8sinit --fail "create service nodeport k8sinit-nodeport-check" -- "${STD_INSTALL[@]}"
expect_code "NodePort 预检遇到其他错误直接失败" 1 "探测集群 NodePort 范围失败"

# 失败即停：RBAC 步骤失败后不再应用 istio
run_k8sinit --fail "sa-rbac.yaml" -- "${STD_INSTALL[@]}"
if [ "$CODE" -ne 0 ] && log_lacks "istio/install-1.15.0.yaml"; then
  ok "RBAC 步骤失败即停"
else
  bad "RBAC 步骤失败即停" "退出码=$CODE"
fi

# 失败即停：istio 应用失败后不再继续 gateway/argo（Istio 清单经 stdin 应用，用等待 CRD 建立作为失败注入点）
run_k8sinit --fail "envoyfilters.networking.istio.io" -- "${STD_INSTALL[@]}" --gateway-nodeport 80
if [ "$CODE" -ne 0 ] && log_lacks "gateway.yaml" && log_lacks "argo/install-3.4.3-all.yaml"; then
  ok "istio 步骤失败即停"
else
  bad "istio 步骤失败即停" "退出码=$CODE；日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -40)"
fi

# ---------------- uninstall ----------------

run_k8sinit -- uninstall --kubeconfig "$KUBECONFIG_FILE" --yes
expect_code "uninstall --yes 退出 0" 0

for ns in pipeline automl jupyter service aihub kubeflow istio-system; do
  if log_has "delete namespace $ns"; then ok "uninstall 删除命名空间 $ns"; else bad "uninstall 删除命名空间 $ns" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -80)"; fi
done

for ns in pipeline automl jupyter service aihub; do
  if log_has "delete pv ${ns}-kubeflow-user-workspace --ignore-not-found"; then
    ok "uninstall 删除 workspace 静态 PV $ns"
  else
    bad "uninstall 删除 workspace 静态 PV $ns" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -100)"
  fi
done

for f in install/kubernetes/istio/install-1.15.0.yaml install/kubernetes/gateway.yaml install/kubernetes/argo/install-3.4.3-all.yaml install/kubernetes/volcano/volcano-development.yaml install/kubernetes/spark/install.yaml install/kubernetes/paddle/crd.yaml install/kubernetes/paddle/operator.yaml install/kubernetes/sa-rbac.yaml install/kubernetes/kubeflow/sa-rbac.yaml install/kubernetes/argo/pipeline-runner-rolebinding.yaml; do
  if log_has "delete -f $ROOT/$f --ignore-not-found"; then
    ok "uninstall 删除 $f"
  else
    bad "uninstall 删除 $f" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -100)"
  fi
done

if log_has "delete -k $ROOT/install/kubernetes/kubeflow/train-operator/manifests/overlays/standalone --ignore-not-found"; then
  ok "uninstall 删除 train-operator"
else
  bad "uninstall 删除 train-operator" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -100)"
fi

if log_has "label node --all cpu- train- notebook- service- org- istio- kubeflow- gpu-"; then
  ok "uninstall 移除节点 label"
else
  bad "uninstall 移除节点 label" "日志：$(cat "$FAKE_KUBECTL_LOG" | grep '### kubectl' | head -100)"
fi

del_line=$(log_line "delete -f $ROOT/install/kubernetes/istio/install-1.15.0.yaml")
ns_del_line=$(log_line "delete namespace pipeline")
pv_del_line=$(log_line "delete pv pipeline-kubeflow-user-workspace")
if [ -n "$del_line" ] && [ -n "$ns_del_line" ] && [ -n "$pv_del_line" ] \
   && [ "$del_line" -lt "$ns_del_line" ] && [ "$ns_del_line" -lt "$pv_del_line" ]; then
  ok "uninstall 先删组件清单（含集群级 CRD/Webhook），再删命名空间，最后删 workspace PV"
else
  bad "uninstall 先删组件清单（含集群级 CRD/Webhook），再删命名空间，最后删 workspace PV" "组件行=$del_line，命名空间行=$ns_del_line，PV 行=$pv_del_line"
fi

run_k8sinit --fail "delete namespace jupyter" -- uninstall --kubeconfig "$KUBECONFIG_FILE" --yes
expect_code "uninstall 某步失败退出非 0" 1

run_k8sinit -- uninstall --kubeconfig "$KUBECONFIG_FILE" --yes --bogus-flag
expect_code "uninstall 未知参数报错" 1 "未知参数"

printf '%d passed, %d failed, %d skipped\n' "$PASS" "$FAIL" "$SKIP"
[ "$FAIL" -eq 0 ]
