#!/usr/bin/env bash
# 接入 k8s/k3s 集群时，初始化平台运行必需的集群侧组件；uninstall 为逆向彻底清理。
# 清单复用同目录下的 install/kubernetes 现有文件，不额外引入依赖。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# 平台业务命名空间（myapp/config.py 的 *_NAMESPACE）：平台不会自动创建，必须预先存在
WORKLOAD_NAMESPACES=(pipeline automl jupyter service aihub)
# 平台基础设施命名空间：istio / argo / 训练算子等控制面组件所在
INFRA_NAMESPACES=(kubeflow istio-system)
ALL_NAMESPACES=("${WORKLOAD_NAMESPACES[@]}" "${INFRA_NAMESPACES[@]}")
# 需要拉取私有仓镜像的命名空间（业务 ns + argo/训练算子所在的 kubeflow）
SECRET_NAMESPACES=("${WORKLOAD_NAMESPACES[@]}" kubeflow)
# 平台默认挂载 kubeflow-user-workspace PVC 的命名空间（model_notebook.py 默认 volume_mount）：
# 各命名空间的 PVC 绑定到指向同一宿主机目录的静态 hostPath PV，跨命名空间共享同一份 workspace
WORKSPACE_PVC_NAMESPACES=("${WORKLOAD_NAMESPACES[@]}")
# 节点探测：验证多节点是同一棵目录树用的标记文件名，以及探测 pod 的 label
WORKSPACE_PROBE_MARKER=".k8sinit-workspace-probe"
WORKSPACE_PROBE_LABEL="app=k8sinit-workspace-probe"

# 组件清单：install 按此顺序应用，uninstall 逆序删除
COMPONENT_MANIFESTS=(
  "istio/install-1.15.0.yaml"
  "gateway.yaml"
  "argo/install-3.4.3-all.yaml"
  "volcano/volcano-development.yaml"
  "spark/install.yaml"
  "paddle/crd.yaml"
  "paddle/operator.yaml"
)
TRAIN_OPERATOR_OVERLAY="kubeflow/train-operator/manifests/overlays/standalone"
# 平台运行态账号权限：pipeline-runner（argo 工作流默认 SA）、kubeflow-pipeline、nni、jupyter-user
RBAC_MANIFESTS=(
  "sa-rbac.yaml"
  "kubeflow/sa-rbac.yaml"
  "argo/pipeline-runner-rolebinding.yaml"
)

# 平台 CRD_INFO（myapp/config.py）依赖的 CRD：缺任何一个，对应功能（任务流/训练/推理/notebook）创建即失败
REQUIRED_CRDS=(
  workflows.argoproj.io
  virtualservices.networking.istio.io
  gateways.networking.istio.io
  tfjobs.kubeflow.org
  pytorchjobs.kubeflow.org
  mpijobs.kubeflow.org
  mxjobs.kubeflow.org
  xgboostjobs.kubeflow.org
  paddlejobs.kubeflow.org
  jobs.batch.volcano.sh
  sparkapplications.sparkoperator.k8s.io
)

# 等 istio / argo 控制面就绪的上限（镜像拉取慢时需放宽）
ROLLOUT_TIMEOUT=300

KUBECONFIG=""
REGISTRY_SERVER=""
REGISTRY_USER=""
REGISTRY_PASSWORD=""
DOCKER_CONFIG=""
SECRET_NAME="hubsecret"
ORG="public"
GATEWAY_NODEPORT="30080"
ASSUME_YES=0
WORKSPACE_HOST_PATH_OPT=""
PROBE_IMAGE=""
# 平台登记的额外镜像仓库 hubsecret（repository.hubsecret 非 hubsecret 的那些，如 registry-example-com），
# 每项格式 <secret名>=<仓库地址>，可重复多次
EXTRA_PULL_SECRETS=()
# 探测 pod 等到结束的上限（秒）
PROBE_TIMEOUT=60

log() { printf '==> %s\n' "$*"; }
die() { printf '错误: %s\n' "$*" >&2; exit 1; }
k() { kubectl --kubeconfig "$KUBECONFIG" "$@"; }

usage() {
  cat <<'EOF'
用法:
  k8sinit.sh install   --kubeconfig <文件> (--registry-server <host> --registry-user <u> --registry-password <p> | --docker-config <config.json>) [选项]
  k8sinit.sh uninstall --kubeconfig <文件> --yes

子命令:
  install     初始化集群侧必需组件：节点 label、7 个命名空间、镜像拉取 secret、
              共享 workspace（静态 hostPath PV/PVC）、其余 PVC、RBAC、Istio（含 kubeflow-gateway）、
              Argo Workflows、Kubeflow training-operator、Volcano、Spark Operator、Paddle Operator
  uninstall   彻底清理：删除上述组件清单（含集群级 CRD/Webhook）、删除全部命名空间
              （其中所有 notebook/任务/PVC 随之删除）、删除 workspace 静态 PV、移除节点 label；
              共享存储上的 workspace 数据保留

选项:
  --kubeconfig <文件>         集群 kubeconfig（必填；就是登记到平台的那份，不读写 ~/.kube/config）
  --registry-server <host>    私有镜像仓库地址（拉取 secret 用）
  --registry-user <u>         私有镜像仓库用户名
  --registry-password <p>     私有镜像仓库密码
  --docker-config <文件>      改用 docker 的 config.json 生成拉取 secret（与 --registry-* 二选一）
  --secret-name <名>          拉取 secret 名称，默认 hubsecret（对应 config.py HUBSECRET）
  --extra-pull-secret <名>=<仓库地址>
                              平台登记的其它镜像仓库拉取 secret（对应平台的 repository.hubsecret，
                              如 registry-example-com=registry.example.com），可重复多次；凭据复用
                              --docker-config 中该仓库的 auth 或 --registry-* 的值
  S3_ENDPOINT / S3_BUCKET / S3_REGION / S3_ACCESS_KEY / S3_SECRET_KEY
                              Argo 产物仓库 s3 配置（环境变量或仓库根 .env.local）；install 必需
                              S3_ENDPOINT / S3_BUCKET / S3_ACCESS_KEY / S3_SECRET_KEY，S3_REGION 可选
  --workspace-host-path <路径> workspace 在节点上的宿主机目录，必须与平台后端看到的是同一份
                              （后端取 .env.local 的 WORKSPACE_HOST_PATH）。未传时依次取：环境变量
                              WORKSPACE_HOST_PATH、仓库根 .env.local 的 WORKSPACE_HOST_PATH，
                              默认 /data/k8s/kubeflow/pipeline/workspace
  --probe-image <镜像>        探测节点目录用的 pod 镜像（需带 sh）；默认取节点已有的 rancher/local-path-provisioner
  --org <资源组>              节点 org label，默认 public（项目组未指定 org 时平台按 org=public 调度）
  --gateway-nodeport <端口>   istio 网关入口 NodePort，默认 30080（k3s 自带 traefik 占用 80，不能沿用清单里的 80）；
                              集群 kube-apiserver 的 service-node-port-range 需包含 8080（清单保留的 8080 网关
                              是平台多端口推理服务入口，上游 rancher 集群配置为 1-65535）
  --yes                       uninstall 不再交互确认
  -h, --help                  显示本帮助
EOF
}

# 取选项值：缺值直接报错，不静默继续
require_value() {
  [[ $# -ge 2 && -n $2 ]] || die "参数 $1 缺少取值"
}

# 从仓库根 .env.local 只读取指定键（不 source 整个文件）；同名键后出现的覆盖先出现的，与 run.sh 一致
env_local_value() {
  local file="$SCRIPT_DIR/../../.env.local" key="$1" line value=''
  [[ -f $file ]] || return 1
  while IFS= read -r line || [[ -n $line ]]; do
    line=${line%$'\r'}
    line=${line#"${line%%[![:space:]]*}"}
    case "$line" in ''|'#'*) continue ;; esac
    line=${line#export }
    [[ $line == *=* && ${line%%=*} == "$key" ]] || continue
    value=${line#*=}
    case "$value" in \"*\") value=${value#\"}; value=${value%\"} ;; \'*\') value=${value#\'}; value=${value%\'} ;; esac
  done < "$file"
  [[ -n $value ]] || return 1
  printf '%s' "$value"
}

# workspace 路径优先级：--workspace-host-path > 环境变量 WORKSPACE_HOST_PATH（.env.local 导出）> 仓库根 .env.local > 上游默认
resolve_workspace_host_path() {
  if [[ -n $WORKSPACE_HOST_PATH_OPT ]]; then
    WORKSPACE_HOST_PATH=$WORKSPACE_HOST_PATH_OPT
  elif [[ -z ${WORKSPACE_HOST_PATH:-} ]]; then
    WORKSPACE_HOST_PATH=$(env_local_value WORKSPACE_HOST_PATH) || WORKSPACE_HOST_PATH='/data/k8s/kubeflow/pipeline/workspace'
  fi
}

# --extra-pull-secret 每项必须是 <secret名>=<仓库地址>；secret 名同时是 K8s 资源名（小写字母数字中划线）
validate_extra_pull_secrets() {
  local pair name server
  [[ ${#EXTRA_PULL_SECRETS[@]} -gt 0 ]] || return 0
  for pair in "${EXTRA_PULL_SECRETS[@]}"; do
    [[ $pair == *=* ]] || die "--extra-pull-secret 格式应为 <名>=<仓库地址>，当前: $pair"
    name=${pair%%=*}
    server=${pair#*=}
    [[ -n $name && -n $server ]] || die "--extra-pull-secret 的名与仓库地址都不能为空，当前: $pair"
    [[ $name =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?$ ]] || die "--extra-pull-secret 的 secret 名不合法（小写字母数字中划线）: $name"
  done
}

parse_args() {
  COMMAND="${1:-}"
  case "$COMMAND" in
    -h|--help) usage; exit 0 ;;
    install|uninstall) shift ;;
    "") usage >&2; exit 1 ;;
    *) die "未知子命令: $COMMAND（可用: install / uninstall）" ;;
  esac

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --kubeconfig) require_value "$@"; KUBECONFIG="$2"; shift 2 ;;
      --registry-server) require_value "$@"; REGISTRY_SERVER="$2"; shift 2 ;;
      --registry-user) require_value "$@"; REGISTRY_USER="$2"; shift 2 ;;
      --registry-password) require_value "$@"; REGISTRY_PASSWORD="$2"; shift 2 ;;
      --docker-config) require_value "$@"; DOCKER_CONFIG="$2"; shift 2 ;;
      --secret-name) require_value "$@"; SECRET_NAME="$2"; shift 2 ;;
      --extra-pull-secret) require_value "$@"; EXTRA_PULL_SECRETS+=("$2"); shift 2 ;;
      --workspace-host-path) require_value "$@"; WORKSPACE_HOST_PATH_OPT="$2"; shift 2 ;;
      --probe-image) require_value "$@"; PROBE_IMAGE="$2"; shift 2 ;;
      --org) require_value "$@"; ORG="$2"; shift 2 ;;
      --gateway-nodeport) require_value "$@"; GATEWAY_NODEPORT="$2"; shift 2 ;;
      --yes) ASSUME_YES=1; shift ;;
      -h|--help) usage; exit 0 ;;
      *) die "未知参数: $1（--help 查看用法）" ;;
    esac
  done

  [[ -n $KUBECONFIG ]] || die "缺少 --kubeconfig <集群 kubeconfig 文件>"
  [[ -f $KUBECONFIG ]] || die "--kubeconfig 文件不存在: $KUBECONFIG"
  resolve_workspace_host_path
  validate_extra_pull_secrets
}

preflight() {
  command -v kubectl >/dev/null 2>&1 || die "未找到 kubectl"
  k get nodes >/dev/null || die "无法连接集群：kubectl --kubeconfig $KUBECONFIG get nodes 失败"
}

# 平台后端以当前用户身份直接读写宿主机 workspace 目录（样本上传/数据集/示例下发）；
# 目录存在但不可写时后端 os.makedirs 直接 PermissionError，这里提前拦截并给出修复命令。
# 本机没有该路径时跳过（远程 kubeconfig 或节点侧独立挂载），节点侧由 probe_workspace_on_nodes 验证。
prepare_workspace_host_dir() {
  [[ -d $WORKSPACE_HOST_PATH ]] || return 0
  if [[ ! -w $WORKSPACE_HOST_PATH ]]; then
    die "workspace 宿主机目录 $WORKSPACE_HOST_PATH 当前用户 $(id -un) 不可写（属主 $(stat -c '%U:%G' "$WORKSPACE_HOST_PATH")）：平台后台上传/下载会 PermissionError。
  修复：sudo chown -R $(id -un):$(id -gn) \"$WORKSPACE_HOST_PATH\" 后重新执行 install"
  fi
}

# 平台 istio 清单固定使用 nodePort 8080（kubeflow-gateway-8080）；集群 kube-apiserver 的
# service-node-port-range 必须包含 8080。用 server dry-run 试探，提前失败并给出集群侧改法
check_nodeport_range() {
  local out
  if out=$(k -n default create service nodeport k8sinit-nodeport-check \
      --tcp=8080:8080 --node-port=8080 --dry-run=server -o name 2>&1); then
    return 0
  fi
  case "$out" in
    # 8080 已被占用说明范围包含 8080（重跑接入时 istio 已建），放行
    *"already allocated"*) return 0 ;;
    *"not in the valid range"*)
      die "集群 kube-apiserver 的 service-node-port-range 未包含 8080（平台 kubeflow-gateway-8080 入口需要）：$out
  集群侧改法：k3d 创建时加 --k3s-arg \"--kube-apiserver-arg=service-node-port-range=8080-32767@server:0\"；kubeadm 等改 kube-apiserver 的 --service-node-port-range" ;;
    *) die "探测集群 NodePort 范围失败：$out" ;;
  esac
}

wait_crd() {
  local crd
  for crd in "$@"; do
    k wait --for=condition=established "crd/$crd" --timeout=120s
  done
}

label_nodes() {
  log "给节点打平台调度 label（cpu/train/notebook/service/org=$ORG/istio/kubeflow）"
  k label node --all cpu=true train=true notebook=true service=true org="$ORG" istio=true kubeflow=true --overwrite
  # GPU 节点平台按 gpu=true 调度；没有 nvidia.com/gpu 的节点不打
  local node gpu
  k get nodes -o jsonpath='{range .items[*]}{.metadata.name}{" "}{.status.allocatable.nvidia\.com/gpu}{"\n"}{end}' |
  while read -r node gpu; do
    [[ -n $node && -n $gpu && $gpu != 0 ]] || continue
    log "GPU 节点 $node 打 gpu=true"
    k label node "$node" gpu=true --overwrite
  done
}

create_namespaces() {
  local ns
  for ns in "${ALL_NAMESPACES[@]}"; do
    log "确保命名空间 $ns"
    k apply -f - <<EOF
apiVersion: v1
kind: Namespace
metadata:
  name: $ns
EOF
  done
}

create_pull_secrets() {
  local ns
  for ns in "${SECRET_NAMESPACES[@]}"; do
    log "在 $ns 建镜像拉取 secret $SECRET_NAME"
    if [[ -n $DOCKER_CONFIG ]]; then
      k create secret generic "$SECRET_NAME" --type=kubernetes.io/dockerconfigjson \
        --from-file=.dockerconfigjson="$DOCKER_CONFIG" -n "$ns" --dry-run=client -o yaml | k apply -f -
    else
      k create secret docker-registry "$SECRET_NAME" --docker-server="$REGISTRY_SERVER" \
        --docker-username="$REGISTRY_USER" --docker-password="$REGISTRY_PASSWORD" \
        -n "$ns" --dry-run=client -o yaml | k apply -f -
    fi
  done
}

# 从 docker config.json 取指定仓库的用户名与密码（逐行输出 user/password）；找不到返回非零
docker_config_credentials() {
  local file=$1 server=$2
  command -v python3 >/dev/null 2>&1 || die "解析 --docker-config 需要 python3"
  python3 - "$file" "$server" <<'PY'
import base64, json, sys
cfg = json.load(open(sys.argv[1]))
auths = cfg.get('auths') or {}
server = sys.argv[2]
entry = auths.get(server) or auths.get(server.rstrip('/')) or auths.get(server.rstrip('/') + '/')
if not entry:
    sys.exit(1)
user, password = entry.get('username'), entry.get('password')
if not user and entry.get('auth'):
    user, _, password = base64.b64decode(entry['auth']).decode().partition(':')
if not user or password is None:
    sys.exit(1)
print(user)
print(password)
PY
}

# 平台可登记多个镜像仓库（repository 表，每个有独立 hubsecret 名）；平台调度 pod 会同时挂
# HUBSECRET 与所用仓库的 hubsecret，缺任何一个 kubelet 都报 FailedToRetrieveImagePullSecret
create_extra_pull_secrets() {
  local pair name server creds user password ns
  [[ ${#EXTRA_PULL_SECRETS[@]} -gt 0 ]] || return 0
  for pair in "${EXTRA_PULL_SECRETS[@]}"; do
    name=${pair%%=*}
    server=${pair#*=}
    if [[ -n $DOCKER_CONFIG ]]; then
      creds=$(docker_config_credentials "$DOCKER_CONFIG" "$server") || \
        die "--extra-pull-secret $pair: --docker-config $DOCKER_CONFIG 里没有仓库 $server 的凭据"
      user=$(printf '%s\n' "$creds" | sed -n '1p')
      password=$(printf '%s\n' "$creds" | sed -n '2p')
    else
      user=$REGISTRY_USER
      password=$REGISTRY_PASSWORD
    fi
    for ns in "${SECRET_NAMESPACES[@]}"; do
      log "在 $ns 建镜像拉取 secret $name（仓库 $server）"
      k create secret docker-registry "$name" --docker-server="$server" \
        --docker-username="$user" --docker-password="$password" \
        -n "$ns" --dry-run=client -o yaml | k apply -f -
    done
  done
}

resolve_probe_image() {
  [[ -z $PROBE_IMAGE ]] || return 0
  # k3s 节点自带 rancher/local-path-provisioner（busybox 基，含 sh）：引用节点上报的镜像名，不拉新镜像
  PROBE_IMAGE=$(k get nodes -o jsonpath='{range .items[*]}{range .status.images[*]}{.names[0]}{"\n"}{end}{end}' |
    grep 'rancher/local-path-provisioner' | head -n 1) || true
  [[ -n $PROBE_IMAGE ]] || die "节点上没有可用的探测镜像：请用 --probe-image 指定节点上已有且带 sh 的镜像"
}

# 探测 pod：固定到指定节点，挂 hostPath(type: Directory) 后在 /ws 跑一条 sh 命令
run_probe_pod() {  # run_probe_pod <pod名> <节点名> <sh 命令>
  k apply -f - <<EOF
apiVersion: v1
kind: Pod
metadata:
  name: $1
  namespace: kubeflow
  labels:
    app: k8sinit-workspace-probe
spec:
  nodeName: $2
  restartPolicy: Never
  containers:
    - name: probe
      image: $PROBE_IMAGE
      imagePullPolicy: IfNotPresent
      command: ["sh", "-c", "$3"]
      volumeMounts:
        - name: ws
          mountPath: /ws
  volumes:
    - name: ws
      hostPath:
        path: $WORKSPACE_HOST_PATH
        type: DirectoryOrCreate
EOF
}

# 等探测 pod 结束：返回 0=成功，1=容器失败，2=超时未结束（打印事件便于定位）
wait_probe_pod() {  # wait_probe_pod <pod名>
  local name=$1 phase elapsed=0
  while :; do
    phase=$(k -n kubeflow get pod "$name" -o jsonpath='{.status.phase}' 2>/dev/null) || phase=''
    case "$phase" in
      Succeeded) return 0 ;;
      Failed) return 1 ;;
    esac
    elapsed=$((elapsed + 2))
    if ((elapsed >= PROBE_TIMEOUT)); then
      k -n kubeflow get events --field-selector "involvedObject.name=$name" 2>/dev/null || true
      return 2
    fi
    sleep 2
  done
}

# 建 PV 前逐节点确认 workspace 目录存在，多节点再确认各节点看到的是同一棵目录树；
# 不满足就失败，避免之后所有 notebook/任务的 /mnt 静默对不上或数据分裂
probe_workspace_on_nodes() {
  resolve_probe_image
  local nodes node first='' last idx=0 name cmd rc
  nodes=$(k get nodes -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{end}')
  [[ -n $nodes ]] || die "集群没有可用节点"
  last=$(printf '%s\n' "$nodes" | wc -l | tr -d ' ')
  trap "k -n kubeflow delete pod -l $WORKSPACE_PROBE_LABEL --ignore-not-found >/dev/null 2>&1 || true" EXIT
  for node in $nodes; do
    idx=$((idx + 1))
    name="k8sinit-ws-probe-$idx"
    if [[ $idx == 1 ]]; then
      first=$node
      # 单节点只需确认目录存在（hostPath type: Directory 已校验）；多节点时第一个节点放标记文件
      if [[ $last == 1 ]]; then cmd='test -d /ws'; else cmd="touch /ws/$WORKSPACE_PROBE_MARKER"; fi
    elif [[ $idx == $last ]]; then
      # 末节点必须能看到标记（同一棵树），并顺手清掉它
      cmd="test -f /ws/$WORKSPACE_PROBE_MARKER && rm -f /ws/$WORKSPACE_PROBE_MARKER"
    else
      cmd="test -f /ws/$WORKSPACE_PROBE_MARKER"
    fi
    log "探测节点 $node 的 workspace 目录 $WORKSPACE_HOST_PATH"
    run_probe_pod "$name" "$node" "$cmd"
    rc=0
    wait_probe_pod "$name" || rc=$?
    if ((rc == 1)) && [[ $idx != 1 ]]; then
      die "节点 $node 上的 $WORKSPACE_HOST_PATH 与节点 $first 不是同一份目录树：各节点需在同一路径挂载同一份共享存储"
    elif ((rc == 1)); then
      die "节点 $node 上无法访问 workspace 目录 $WORKSPACE_HOST_PATH"
    elif ((rc == 2)); then
      die "节点 $node 上探测 pod 超时未结束（$PROBE_TIMEOUT 秒）：目录 $WORKSPACE_HOST_PATH 可能不存在，或探测镜像 $PROBE_IMAGE 拉取失败"
    fi
  done
  k -n kubeflow delete pod -l "$WORKSPACE_PROBE_LABEL" --ignore-not-found
  trap - EXIT
}

# 共享 workspace：每业务 ns 一个静态 hostPath PV（同一宿主机目录）+ 绑定它的 PVC。
# 后端代码按宿主机路径直读 workspace，平台又默认跨模块共享同一份 /mnt/<user>，所以不能用按命名空间/节点隔离的动态卷
create_workspace_pvcs() {
  local ns
  for ns in "${WORKSPACE_PVC_NAMESPACES[@]}"; do
    log "在 $ns 建共享 workspace：PV ${ns}-kubeflow-user-workspace -> $WORKSPACE_HOST_PATH（hostPath RWX Retain）"
    k apply -f - <<EOF
apiVersion: v1
kind: PersistentVolume
metadata:
  name: ${ns}-kubeflow-user-workspace
spec:
  capacity:
    storage: 500Gi
  accessModes:
    - ReadWriteMany
  hostPath:
    path: $WORKSPACE_HOST_PATH
  persistentVolumeReclaimPolicy: Retain
  storageClassName: ""
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: kubeflow-user-workspace
  namespace: $ns
spec:
  accessModes:
    - ReadWriteMany
  resources:
    requests:
      storage: 500Gi
  storageClassName: ""
  volumeName: ${ns}-kubeflow-user-workspace
EOF
  done
}

# 平台对象存储（s3 协议）：Argo Workflow 产物仓库连接信息取环境变量或仓库根 .env.local
load_s3_settings() {
  local key val
  for key in S3_ENDPOINT S3_BUCKET S3_REGION S3_ACCESS_KEY S3_SECRET_KEY; do
    val=${!key:-}
    if [[ -z $val ]]; then
      val=$(env_local_value "$key" 2>/dev/null) || val=""
    fi
    printf -v "$key" '%s' "$val"
  done
  [[ -n $S3_ENDPOINT ]] || die "S3_ENDPOINT 未配置：请在环境变量或 .env.local 中设置（Argo 产物仓库 s3 地址）"
  [[ -n $S3_BUCKET ]] || die "S3_BUCKET 未配置：请在环境变量或 .env.local 中设置（Argo 产物仓库桶名）"
  [[ -n $S3_ACCESS_KEY ]] || die "S3_ACCESS_KEY 未配置：请在环境变量或 .env.local 中设置"
  [[ -n $S3_SECRET_KEY ]] || die "S3_SECRET_KEY 未配置：请在环境变量或 .env.local 中设置"
}

create_s3_secret() {
  local ns
  for ns in "${WORKLOAD_NAMESPACES[@]}"; do
    log "在 $ns 建对象存储 secret s3-cred"
    k apply -f - <<EOF
apiVersion: v1
kind: Secret
metadata:
  name: s3-cred
  namespace: $ns
stringData:
  accesskey: "$S3_ACCESS_KEY"
  secretkey: "$S3_SECRET_KEY"
type: Opaque
EOF
  done
}

# Argo Workflow 产物仓库 s3 配置：由 S3_ENDPOINT / S3_BUCKET / S3_REGION 生成并 patch 到 workflow-controller-configmap
patch_argo_s3_repository() {
  local endpoint=$S3_ENDPOINT insecure=true patch
  case "$endpoint" in
    https://*) insecure=false; endpoint=${endpoint#https://} ;;
    http://*) endpoint=${endpoint#http://} ;;
  esac
  endpoint=${endpoint%/}
  patch=$(python3 - "$endpoint" "$S3_BUCKET" "$S3_REGION" "$insecure" <<'PY'
import json, sys
endpoint, bucket, region, insecure = sys.argv[1:5]
lines = ['archiveLogs: true', 's3:', f'  endpoint: {endpoint}', f'  bucket: {bucket}', f'  insecure: {insecure}']
if region:
    lines.append(f'  region: {region}')
lines += ['  accessKeySecret:', '    name: s3-cred', '    key: accesskey', '  secretKeySecret:', '    name: s3-cred', '    key: secretkey']
print(json.dumps({'data': {'artifactRepository': '\n'.join(lines) + '\n'}}))
PY
)
  log "配置 Argo artifactRepository（s3 $endpoint/$S3_BUCKET）"
  k -n kubeflow patch configmap workflow-controller-configmap --type merge -p "$patch"
}

apply_rbac() {
  local f
  for f in "${RBAC_MANIFESTS[@]}"; do
    log "应用 RBAC: $f"
    k apply -f "$SCRIPT_DIR/$f"
  done
}

# 按文档类型切分多文档清单：crds 只输出 CustomResourceDefinition，rest 输出其余对象
split_istio_manifest() {  # split_istio_manifest <crds|rest>
  local want=$1
  awk -v want="$want" '
    function flush() {
      if (buf != "" && ((want == "crds") == is_crd)) printf "%s---\n", buf
      buf = ""
      is_crd = 0
    }
    $0 == "---" { flush(); next }
    $0 ~ /^kind: CustomResourceDefinition[[:space:]]*$/ { is_crd = 1 }
    { buf = buf $0 "\n" }
    END { flush() }
  '
}

apply_istio() {
  local manifest="$SCRIPT_DIR/istio/install-1.15.0.yaml" transformed
  if [[ $GATEWAY_NODEPORT == 80 ]]; then
    log "读取 Istio: istio/install-1.15.0.yaml（网关 nodePort 保持 80）"
  else
    log "读取 Istio: istio/install-1.15.0.yaml（网关 nodePort 80 -> $GATEWAY_NODEPORT）"
  fi
  transformed=$(cat "$manifest")
  if [[ $GATEWAY_NODEPORT != 80 ]]; then
    # 清单里只有 istio-ingressgateway 的 http2 端口写死 nodePort: 80，必须改掉：
    # k3s 自带 traefik 占着 80，且 kubeadm 默认 NodePort 范围也不含 80
    transformed=$(sed "s/^      nodePort: 80\$/      nodePort: $GATEWAY_NODEPORT/" "$manifest")
    [[ $transformed == *"nodePort: $GATEWAY_NODEPORT"* ]] || die "未在 $manifest 找到 nodePort: 80，清单结构已变化，需人工核对"
  fi
  # kubectl apply 提交前按已缓存的 REST 映射解析整批对象：同一批新建的 CRD 对 EnvoyFilter 等对象不可见，
  # 必须先把 CRD 应用完并等其 established，再应用其余对象
  log "应用 Istio CRD: istio/install-1.15.0.yaml"
  printf '%s\n' "$transformed" | split_istio_manifest crds | k apply -f -
  wait_crd virtualservices.networking.istio.io gateways.networking.istio.io envoyfilters.networking.istio.io
  log "应用 Istio 组件: istio/install-1.15.0.yaml"
  printf '%s\n' "$transformed" | split_istio_manifest rest | k apply -f -
  k -n istio-system rollout status deploy/istiod --timeout="${ROLLOUT_TIMEOUT}s"
  k -n istio-system rollout status deploy/istio-ingressgateway --timeout="${ROLLOUT_TIMEOUT}s"
  log "应用网关定义: gateway.yaml"
  k apply -f "$SCRIPT_DIR/gateway.yaml"
}

apply_argo() {
  log "应用 Argo Workflows: argo/install-3.4.3-all.yaml"
  k apply -f "$SCRIPT_DIR/argo/install-3.4.3-all.yaml"
  wait_crd workflows.argoproj.io
  k -n kubeflow rollout status deploy/workflow-controller --timeout="${ROLLOUT_TIMEOUT}s"
}

apply_train_operator() {
  log "应用 Kubeflow training-operator（tfjob/pytorchjob/mpijob/mxjob/xgboostjob）"
  k apply -k "$SCRIPT_DIR/$TRAIN_OPERATOR_OVERLAY"
}

apply_other_operators() {
  log "应用 Volcano: volcano/volcano-development.yaml"
  k apply -f "$SCRIPT_DIR/volcano/volcano-development.yaml"
  wait_crd jobs.batch.volcano.sh
  log "应用 Spark Operator: spark/install.yaml"
  k apply -f "$SCRIPT_DIR/spark/install.yaml"
  log "应用 Paddle Operator: paddle/crd.yaml + paddle/operator.yaml"
  k apply -f "$SCRIPT_DIR/paddle/crd.yaml"
  k apply -f "$SCRIPT_DIR/paddle/operator.yaml"
}

verify_required() {
  log "校验平台依赖的 CRD 与网关对象"
  local crd
  for crd in "${REQUIRED_CRDS[@]}"; do
    k get crd "$crd" >/dev/null || die "CRD $crd 不存在：对应组件未装成功或清单已变化"
  done
  k -n kubeflow get gateway kubeflow-gateway >/dev/null || die "网关对象 kubeflow/kubeflow-gateway 不存在：notebook 与推理服务入口不可用"
}

print_entry() {
  local ip
  echo
  echo "初始化完成。"
  for ip in $(k get nodes -o jsonpath='{range .items[*]}{.status.addresses[?(@.type=="InternalIP")].address}{"\n"}{end}'); do
    if [[ $GATEWAY_NODEPORT == 80 ]]; then
      echo "网关入口: http://$ip"
    else
      echo "网关入口: http://$ip:$GATEWAY_NODEPORT"
    fi
  done
  cat <<EOF
把入口写入平台 myapp/config.py 的 CLUSTERS.<集群名>.HOST（带端口时写成 ip:port，
如 192.168.1.10:$GATEWAY_NODEPORT；配多个用 | 分隔）。
说明: workspace 共享目录 $WORKSPACE_HOST_PATH 已做成各命名空间共享的静态 hostPath PV；
      平台后端（.env.local 的 WORKSPACE_HOST_PATH）与所有节点必须看到同一份目录：
      k3d 创建集群时挂载（-v $WORKSPACE_HOST_PATH:$WORKSPACE_HOST_PATH@server:0），
      多节点 / 远程节点用 NFS/CephFS 在同一路径挂载。
      多端口推理服务的 8080 网关走节点 8080 端口（kubeflow-gateway-8080）；
      k3d 集群需在创建时把网关端口映射到宿主机（-p $GATEWAY_NODEPORT:$GATEWAY_NODEPORT@loadbalancer）。
EOF
}

do_install() {
  if [[ -z $DOCKER_CONFIG ]]; then
    [[ -n $REGISTRY_SERVER && -n $REGISTRY_USER && -n $REGISTRY_PASSWORD ]] || \
      die "缺少镜像仓库凭据：传 --registry-server、--registry-user、--registry-password，或改用 --docker-config <docker config.json>"
  else
    [[ -f $DOCKER_CONFIG ]] || die "--docker-config 文件不存在: $DOCKER_CONFIG"
  fi
  [[ $GATEWAY_NODEPORT =~ ^[0-9]+$ ]] || die "--gateway-nodeport 必须是端口数字: $GATEWAY_NODEPORT"
  [[ $GATEWAY_NODEPORT != 8080 ]] || die "--gateway-nodeport 不能是 8080（该端口固定给 kubeflow-gateway-8080）"

  preflight
  check_nodeport_range
  prepare_workspace_host_dir
  label_nodes
  create_namespaces
  probe_workspace_on_nodes
  create_pull_secrets
  create_extra_pull_secrets
  create_workspace_pvcs
  load_s3_settings
  create_s3_secret
  apply_rbac
  apply_istio
  apply_argo
  patch_argo_s3_repository
  apply_train_operator
  apply_other_operators
  verify_required
  print_entry
}

confirm_uninstall() {
  [[ $ASSUME_YES == 1 ]] && return
  [[ -t 0 ]] || die "uninstall 会删除全部命名空间及其中数据，非交互环境需显式传 --yes"
  echo "uninstall 将删除全部平台组件与命名空间（pipeline/automl/jupyter/service/aihub/kubeflow/istio-system），"
  echo "其中所有 notebook、任务与 PVC 数据不可恢复。"
  printf '输入 yes 确认: '
  local answer
  read -r answer
  [[ $answer == yes ]] || die "已取消"
}

do_uninstall() {
  confirm_uninstall
  preflight

  log "删除组件清单（含集群级 CRD / ClusterRole / Webhook），逆序"
  local i f
  for ((i = ${#COMPONENT_MANIFESTS[@]} - 1; i >= 0; i--)); do
    f="${COMPONENT_MANIFESTS[$i]}"
    log "删除 $f"
    k delete -f "$SCRIPT_DIR/$f" --ignore-not-found
  done
  log "删除 Kubeflow training-operator"
  k delete -k "$SCRIPT_DIR/$TRAIN_OPERATOR_OVERLAY" --ignore-not-found
  for f in "${RBAC_MANIFESTS[@]}"; do
    log "删除 RBAC: $f"
    k delete -f "$SCRIPT_DIR/$f" --ignore-not-found
  done

  log "删除命名空间（连同其中所有 notebook / 任务 / PVC 数据）"
  local ns
  for ns in "${ALL_NAMESPACES[@]}"; do
    k delete namespace "$ns" --ignore-not-found --timeout=300s
  done

  log "删除 workspace 静态 PV（共享存储上的数据保留）"
  for ns in "${WORKSPACE_PVC_NAMESPACES[@]}"; do
    k delete pv "${ns}-kubeflow-user-workspace" --ignore-not-found
  done

  log "移除节点 label"
  k label node --all cpu- train- notebook- service- org- istio- kubeflow- gpu-

  echo "清理完成。共享存储上的 workspace 数据（$WORKSPACE_HOST_PATH）保留；动态 PV 由存储类回收策略决定。"
}

main() {
  parse_args "$@"
  case "$COMMAND" in
    install) do_install ;;
    uninstall) do_uninstall ;;
  esac
}

main "$@"
