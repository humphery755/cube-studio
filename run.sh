#!/usr/bin/env bash
# run.sh —— cube-studio 的打包与运行入口
#
# dev 是本地开发：后端、前端都在宿主机跑，数据库和 Redis 用已经安装好的，连接信息取 .env.local。
# docker（prod）才是服务器部署：构建并推送镜像；部署仍在 k8s，脚本不操作集群。
#
# 本地开发：
#   ./run.sh dev install                      # 建 Python 3.11 venv、装依赖、检查宿主路径、初始化数据
#   ./run.sh dev build                        # 装三个前端的依赖，构建 vision / visionPlus 静态产物
#   ./run.sh dev start [--no-frontend] [--with-vision]
#                                             # 后台起后端（热重载），前台起前端 dev server
#   ./run.sh dev stop | logs [backend|vision|visionPlus] | status
#
# 生产：
#   ./run.sh prod build [--skip-frontend-build]
#   IMAGE_REGISTRY=harbor.example.com/cube-studio ./run.sh prod push
#
# 变量：
#   IMAGE_REGISTRY  镜像仓库前缀。prod push 必须显式设置；prod build 不设时用上游名字，只在本地。
#   IMAGE_TAG       镜像 tag，默认 git describe --tags --always。
#   BACKEND_PORT    dev 下后端端口，默认 8080。
#
# 设计文档：docs/superpowers/specs/2026-12-15-run-sh-design.md

set -euo pipefail

ROOT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
BACKEND_DOCKERFILE="$ROOT_DIR/install/docker/Dockerfile"
FRONTEND_DOCKERFILE="$ROOT_DIR/install/docker/dockerFrontend/Dockerfile"
BRAND_DOCKERFILE="$ROOT_DIR/dev/common/Dockerfile"
REQUIREMENTS_FILE="$ROOT_DIR/install/docker/requirements.txt"
FRONTEND_OUT="$ROOT_DIR/myapp/static/appbuilder/frontend"
VISION_OUT="$ROOT_DIR/myapp/static/appbuilder/vison"
VISION_PLUS_OUT="$ROOT_DIR/myapp/static/appbuilder/visonPlus"
DIST_CHAT="$FRONTEND_OUT/distChat"
DEFAULT_REGISTRY=ccr.ccs.tencentyun.com/cube-studio
BACKEND_BASE_IMAGE="$DEFAULT_REGISTRY/kubeflow-dashboard:base-python3.9-20260501"

# dev：环境配置、Python 环境、运行期目录与端口。
ENV_LOCAL_FILE="$ROOT_DIR/.env.local"
VENV_DIR="$ROOT_DIR/.venv"
DEV_PYTHON_VERSION=3.11
DEV_RUNTIME_DIR="${TMPDIR:-/tmp}/cubestudio-dev"
BACKEND_PORT="${BACKEND_PORT:-8080}"
FRONTEND_DEV_PORT="${FRONTEND_DEV_PORT:-3000}"
VISION_DEV_PORT="${VISION_DEV_PORT:-3001}"
VISION_PLUS_DEV_PORT="${VISION_PLUS_DEV_PORT:-3002}"

# 后端代码把下面三个路径写死了，宿主机上要与容器一致（dev install 会检查并给出命令）。
HOST_DATA_DIR=/data/k8s/kubeflow
HOST_MYAPP_HOME=/home/myapp
HOST_CUBE_HOME=/cube-studio

# distChat 的临时备份目录；空串表示当前没有备份。
DIST_CHAT_BACKUP=""

log() { printf '[%s] %s\n' "$(date '+%F %T')" "$*"; }
die() { printf '[%s] 错误: %s\n' "$(date '+%F %T')" "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
用法: ./run.sh <环境> <子命令>

本地开发（宿主机；数据库和 Redis 用已经安装好的，连接信息取 .env.local）:
  dev install                         建 Python 3.11 venv、装依赖、检查宿主路径、初始化数据
  dev build                           装三个前端依赖，构建 vision / visionPlus 静态产物
  dev start [--no-frontend] [--with-vision]
                                      后台起后端（热重载），前台起前端 dev server
  dev stop | logs [backend|vision|visionPlus] | status

生产（容器；只构建/推送镜像，部署仍在 k8s）:
  prod build [--skip-frontend-build]  构建前端产物 → 后端镜像 → 前端镜像 → 品牌化
  prod push                           推送前后端镜像（必须设置 IMAGE_REGISTRY）

示例库镜像（系统示例运行依赖的镜像族，镜像源在各目录 build.sh）:
  example build [族...]               构建示例库镜像族，无参=全部
                                      （族: notebook | serving | nni | theia | pipeline）
  example list                        查看各族镜像清单
                                      IMAGE_REGISTRY 设了推该仓库，未设只本地构建（上游名）

变量:
  IMAGE_REGISTRY  镜像仓库前缀；prod push / example build 推送必须显式设置
  IMAGE_TAG       镜像 tag，默认 git describe --tags --always
  BACKEND_PORT    dev 下后端端口，默认 8080
EOF
}

require_cmd() {
  local missing=()
  local cmd
  for cmd in "$@"; do
    command -v "$cmd" >/dev/null 2>&1 || missing+=("$cmd")
  done
  [ "${#missing[@]}" -eq 0 ] || die "缺少命令: ${missing[*]}"
}

require_docker() {
  docker info >/dev/null 2>&1 || die "docker 守护进程不可用（docker info 失败）"
}

# 默认 tag 只取 commit，不带 -dirty：前端重建会改动强制入库的 bundle，
# 带 -dirty 时 build 之后 push 算出的 tag 会变，找不到刚构建的镜像。
image_tag() {
  if [ -n "${IMAGE_TAG:-}" ]; then
    printf '%s\n' "$IMAGE_TAG"
    return
  fi
  local tag
  tag=$(git -C "$ROOT_DIR" describe --tags --always 2>/dev/null) \
    || die "无法从 git 推断镜像 tag，请显式设置 IMAGE_TAG"
  printf '%s\n' "$tag"
}

# image_tag 失败时在命令替换的子 shell 里 die，这里必须跟着失败，不能带着空 tag 返回。
backend_image() {
  local tag
  tag=$(image_tag) || return 1
  printf '%s/kubeflow-dashboard:%s\n' "${IMAGE_REGISTRY:-$DEFAULT_REGISTRY}" "$tag"
}

frontend_image() {
  local tag
  tag=$(image_tag) || return 1
  printf '%s/kubeflow-dashboard-frontend:%s\n' "${IMAGE_REGISTRY:-$DEFAULT_REGISTRY}" "$tag"
}

# 返回 0=端口被占用，1=空闲，2=无法判断（没有 ss，或 ss 执行失败）。
port_in_use() {
  command -v ss >/dev/null 2>&1 || return 2
  local out
  out=$(ss -tlnH "sport = :$1" 2>/dev/null) || return 2
  [ -n "$out" ]
}

check_port_free() {
  local port=$1 what=$2 status=0
  port_in_use "$port" || status=$?
  case "$status" in
    2) log "无法判断端口是否被占用（ss 不可用或执行失败），跳过端口预检: $port（$what）" ;;
    1) ;;
    *) die "端口 $port（$what）已被占用: $(ss -tlnpH "sport = :$port" 2>/dev/null | head -n 1)" ;;
  esac
}

# 前端构建退出码为 0 也不代表有产物，所以三个产物目录都要看到 index.html 和主 bundle。
verify_frontend_output() {
  local dir=$1 name=$2
  [ -f "$dir/index.html" ] || die "$name 产物缺少 index.html: $dir"
  compgen -G "$dir/static/js/main.*.js" >/dev/null \
    || die "$name 产物缺少主 bundle（static/js/main.*.js）: $dir"
}

# 前端构建互斥（R8）：三个前端共享 myapp/static/appbuilder 产物目录（emptyDirSync/copyPublicFolder 非原子），
# 并发构建会互相清空触发 EEXIST/产物缺失。flock 非阻塞独占锁，抢不到即报错退出；锁随 run.sh 进程持有。
acquire_frontend_build_lock() {
  require_cmd flock
  mkdir -p "$DEV_RUNTIME_DIR"
  exec {FRONTEND_BUILD_LOCK_FD}>"$DEV_RUNTIME_DIR/frontend-build.lock"
  flock -n "$FRONTEND_BUILD_LOCK_FD" \
    || die "已有前端构建在进行（锁文件 $DEV_RUNTIME_DIR/frontend-build.lock），请等其结束后重试"
}

# 镜像里的三份前端产物和 distChat 都要在；缺哪个就报哪个。
verify_frontend_image() {
  local image=$1
  docker run --rm --entrypoint sh "$image" -c '
    for f in /data/web/frontend/index.html \
             /data/web/static/appbuilder/frontend/index.html \
             /data/web/static/appbuilder/vison/index.html \
             /data/web/static/appbuilder/visonPlus/index.html \
             /data/web/frontend/distChat/index.html; do
      [ -f "$f" ] || { echo "缺少 $f" >&2; exit 1; }
    done
  ' || die "镜像自检失败: $image"
}

# myapp/frontend 的构建会清空产物目录，distChat 是入库的预构建资产，必须先备份。
backup_distchat() {
  [ -d "$DIST_CHAT" ] || die "缺少 $DIST_CHAT（智能对话前端），无法备份"
  DIST_CHAT_BACKUP=$(mktemp -d)
  cp -a "$DIST_CHAT" "$DIST_CHAT_BACKUP/distChat"
}

restore_distchat() {
  [ -n "$DIST_CHAT_BACKUP" ] || return 0
  if [ -d "$DIST_CHAT_BACKUP/distChat" ]; then
    mkdir -p "$DIST_CHAT"
    cp -a "$DIST_CHAT_BACKUP/distChat/." "$DIST_CHAT/"
    log "已恢复 $DIST_CHAT"
  fi
  rm -rf "$DIST_CHAT_BACKUP"
  DIST_CHAT_BACKUP=""
}

# ---------- 依赖核对 ----------

# 逐条比对 requirements（name==version）与 pip freeze 的输出；有问题时逐行打印并返回 1。
# 包名按 PEP 503 归一（大小写、._- 视为同一个字符），版本原样比较。
compare_requirements() {
  local file=$1 freeze=$2 line name want key got lineno=0 problems=""
  freeze=$(printf '%s\n' "$freeze" \
    | awk -F'==' 'NF >= 2 { n = tolower($1); gsub(/[._-]+/, "-", n); print n "==" $2 }')
  while IFS= read -r line || [ -n "$line" ]; do
    lineno=$((lineno + 1))
    line=${line%%#*}
    line=${line#"${line%%[![:space:]]*}"}
    line=${line%"${line##*[![:space:]]}"}
    [ -n "$line" ] || continue
    case "$line" in
      *==*) ;;
      *) printf '第 %s 行不是 name==version 形式: %s\n' "$lineno" "$line"; return 1 ;;
    esac
    name=${line%%==*}
    want=${line#*==}
    key=$(printf '%s' "$name" | awk '{ n = tolower($0); gsub(/[._-]+/, "-", n); print n }')
    got=$(awk -F'==' -v k="$key" '$1 == k { print $2; exit }' <<<"$freeze")
    if [ -z "$got" ]; then
      problems+="缺少 $name==$want"$'\n'
    elif [ "$got" != "$want" ]; then
      problems+="$name 需要 $want，实际是 $got"$'\n'
    fi
  done < "$file"
  if [ -n "$problems" ]; then
    printf '%s' "$problems"
    return 1
  fi
}

# 后端镜像里的 Python 依赖来自远程 base 镜像，这里按仓库的 requirements.txt 逐条核对。
verify_backend_deps() {
  local image=$1 freeze problems
  freeze=$(docker run --rm -e PIP_DISABLE_PIP_VERSION_CHECK=1 --entrypoint python "$image" -m pip list --format=freeze 2>/dev/null) \
    || die "无法读取镜像 $image 里的 Python 依赖（python -m pip list 失败）"
  problems=$(compare_requirements "$REQUIREMENTS_FILE" "$freeze") \
    || die "后端镜像 $image 的 Python 依赖与 $REQUIREMENTS_FILE 不一致:
$problems
镜像里的依赖来自 base 镜像 $BACKEND_BASE_IMAGE，它构建时装的不是本仓库当前的 requirements.txt。
按本仓库的依赖重建 base 镜像（tag 要与 install/docker/Dockerfile 的 FROM 一致）:
  docker build --network=host -t $BACKEND_BASE_IMAGE -f install/docker/Dockerfile-base .
然后重新执行本次构建。"
}

# ---------- 本地开发：环境 ----------

# 读取 KEY=VALUE 文件并 export；值不打印。支持 export 前缀、成对引号、# 注释行。
load_env_file() {
  local file=$1 line key value lineno=0
  [ -f "$file" ] || die "缺少 $file"
  while IFS= read -r line || [ -n "$line" ]; do
    lineno=$((lineno + 1))
    line=${line%$'\r'}
    line=${line#"${line%%[![:space:]]*}"}
    case "$line" in ''|'#'*) continue ;; esac
    line=${line#export }
    [[ "$line" == *=* ]] || die "$file 第 $lineno 行不是 KEY=VALUE 形式"
    key=${line%%=*}
    value=${line#*=}
    [[ "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || die "$file 第 $lineno 行的键名不合法: $key"
    case "$key" in
      PATH|HOME|USER|SHELL|PWD|IFS|LD_PRELOAD|LD_LIBRARY_PATH|PYTHONPATH)
        die "$file 第 $lineno 行不允许覆盖 $key" ;;
    esac
    case "$value" in
      \"*\") value=${value#\"}; value=${value%\"} ;;
      \'*\') value=${value#\'}; value=${value%\'} ;;
    esac
    printf -v "$key" '%s' "$value"
    export "$key"
  done < "$file"
}

urlencode() {
  local LC_ALL=C s=$1 out="" i c
  for ((i = 0; i < ${#s}; i++)); do
    c=${s:i:1}
    case "$c" in
      [A-Za-z0-9._~-]) out+=$c ;;
      *) printf -v c '%%%02X' "'$c"; out+=$c ;;
    esac
  done
  printf '%s' "$out"
}

# 把 .env.local 里的 MYSQL_URL / MYSQL_USER / MYSQL_PASSWD / REDIS_URL 转成后端认的环境变量。
derive_backend_env() {
  local url userinfo host port db pass
  [ -n "${MYSQL_URL:-}" ] || die "${ENV_LOCAL_FILE##*/} 缺少 MYSQL_URL"
  [ -n "${MYSQL_USER:-}" ] || die "${ENV_LOCAL_FILE##*/} 缺少 MYSQL_USER"
  [ -n "${MYSQL_PASSWD+set}" ] || die "${ENV_LOCAL_FILE##*/} 缺少 MYSQL_PASSWD"
  [ -n "${REDIS_URL:-}" ] || die "${ENV_LOCAL_FILE##*/} 缺少 REDIS_URL"

  url=${MYSQL_URL#*://}
  [[ "$url" == *@* ]] && url=${url#*@}   # URL 自带的用户信息不用，以 MYSQL_USER / MYSQL_PASSWD 为准
  db=""
  if [[ "$url" == */* ]]; then
    db=${url#*/}
    db=${db%%\?*}
    url=${url%%/*}
  fi
  host=$url
  port=3306
  if [[ "$host" == *:* ]]; then
    port=${host##*:}
    host=${host%:*}
  fi
  [ -n "$host" ] || die "MYSQL_URL 里没有主机名"
  [[ "$host" == *'['* ]] && die "MYSQL_URL 暂不支持 IPv6 地址"
  db=${MYSQL_DB:-$db}
  db=${db:-kubeflow}
  export MYSQL_SERVICE="mysql+pymysql://$(urlencode "$MYSQL_USER"):$(urlencode "$MYSQL_PASSWD")@$host:$port/$db?charset=utf8mb4"

  url=${REDIS_URL#*://}
  pass=""
  if [[ "$url" == *@* ]]; then
    userinfo=${url%%@*}
    url=${url#*@}
    [[ "$userinfo" == *:* ]] && pass=${userinfo#*:}
  fi
  url=${url%%/*}
  host=$url
  port=6379
  if [[ "$host" == *:* ]]; then
    port=${host##*:}
    host=${host%:*}
  fi
  [ -n "$host" ] || die "REDIS_URL 里没有主机名"
  [[ "$host" == *'['* ]] && die "REDIS_URL 暂不支持 IPv6 地址"
  export REDIS_HOST="$host" REDIS_PORT="$port" REDIS_PASSWORD="$pass"
  export ENVIRONMENT="${ENVIRONMENT:-DEV}"
}

# 后端把容器路径写死了：数据目录、/home/myapp/myapp、/cube-studio/aihub 都要在宿主机上能解析。
verify_host_paths() {
  local missing="" d
  for d in "$HOST_DATA_DIR/pipeline/workspace" "$HOST_DATA_DIR/dataset" "$HOST_DATA_DIR/global"; do
    if [ ! -d "$d" ]; then
      missing+="目录不存在: $d"$'\n'
    elif [ ! -w "$d" ]; then
      missing+="目录不可写: $d"$'\n'
    fi
  done
  [ "$(readlink -f "$HOST_MYAPP_HOME/myapp" 2>/dev/null)" = "$(readlink -f "$ROOT_DIR")" ] \
    || missing+="$HOST_MYAPP_HOME/myapp 没有指向 $ROOT_DIR"$'\n'
  [ -d "$HOST_MYAPP_HOME/kubeconfig" ] || missing+="目录不存在: $HOST_MYAPP_HOME/kubeconfig"$'\n'
  [ "$(readlink -f "$HOST_CUBE_HOME/aihub" 2>/dev/null)" = "$(readlink -f "$ROOT_DIR/aihub")" ] \
    || missing+="$HOST_CUBE_HOME/aihub 没有指向 $ROOT_DIR/aihub"$'\n'
  [ -z "$missing" ] || die "宿主机路径与后端写死的容器路径不一致:
${missing}需要一次性准备（之后不再需要 root）:
  sudo mkdir -p $HOST_MYAPP_HOME $HOST_CUBE_HOME $HOST_DATA_DIR/{pipeline/workspace,dataset,global}
  sudo ln -sfn \"$ROOT_DIR\" $HOST_MYAPP_HOME/myapp
  sudo ln -sfn \"$ROOT_DIR/install/docker/kubeconfig\" $HOST_MYAPP_HOME/kubeconfig
  sudo ln -sfn \"$ROOT_DIR/aihub\" $HOST_CUBE_HOME/aihub
  sudo chown -R \"\$USER\" $HOST_DATA_DIR"
}

warn_if_kubeconfig_empty() {
  local kubeconfig="$ROOT_DIR/install/docker/kubeconfig/dev-kubeconfig"
  if [ ! -s "$kubeconfig" ]; then
    log "警告: $kubeconfig 为空，Notebook、训练、推理服务、镜像构建、service_pipeline 等需要 k8s 的功能不可用。"
    log "      把可用的 kubeconfig 放到该路径后重新启动；myapp/config.py 里 CLUSTERS.dev.HOST 也要改成 k8s 的 istio ingressgateway IP。"
  fi
}

ensure_venv() {
  require_cmd uv
  if [ -x "$VENV_DIR/bin/python" ]; then
    local ver
    ver=$("$VENV_DIR/bin/python" -c 'import sys; print("%d.%d" % sys.version_info[:2])')
    [ "$ver" = "$DEV_PYTHON_VERSION" ] \
      || die "$VENV_DIR 是 Python $ver，不是 $DEV_PYTHON_VERSION；删除该目录后重新 ./run.sh dev install"
  else
    log "创建 $VENV_DIR（Python $DEV_PYTHON_VERSION）"
    (cd "$ROOT_DIR" && uv venv --python "$DEV_PYTHON_VERSION" "$VENV_DIR")
  fi
  log "安装 $REQUIREMENTS_FILE"
  (cd "$ROOT_DIR" && uv pip install --python "$VENV_DIR/bin/python" -r "$REQUIREMENTS_FILE")
}

verify_venv_deps() {
  local freeze problems
  freeze=$(uv pip list --python "$VENV_DIR/bin/python" --format=freeze 2>/dev/null) \
    || die "无法读取 $VENV_DIR 里的 Python 依赖（uv pip list 失败）"
  problems=$(compare_requirements "$REQUIREMENTS_FILE" "$freeze") \
    || die "$VENV_DIR 的 Python 依赖与 $REQUIREMENTS_FILE 不一致:
$problems
重新执行 ./run.sh dev install 安装依赖。"
}

# 在仓库根目录执行命令；myapp init 里的子进程用 python 调起，所以把 venv 放在 PATH 最前面。
run_in_repo() {
  (cd "$ROOT_DIR" && PATH="$VENV_DIR/bin:$PATH" "$@")
}

# ---------- 本地开发：install / build ----------

# 只准备缺的部分；已经就绪就不再 sudo。sudo 要交互输入密码，没有终端时会失败。
prepare_host_paths() {
  local d missing=0
  for d in "$HOST_DATA_DIR/pipeline/workspace" "$HOST_DATA_DIR/dataset" "$HOST_DATA_DIR/global"; do
    { [ -d "$d" ] && [ -w "$d" ]; } || missing=1
  done
  [ "$(readlink -f "$HOST_MYAPP_HOME/myapp" 2>/dev/null)" = "$(readlink -f "$ROOT_DIR")" ] || missing=1
  [ -d "$HOST_MYAPP_HOME/kubeconfig" ] || missing=1
  [ "$(readlink -f "$HOST_CUBE_HOME/aihub" 2>/dev/null)" = "$(readlink -f "$ROOT_DIR/aihub")" ] || missing=1
  if [ "$missing" = 0 ]; then
    return 0
  fi

  log "宿主机路径需要一次性准备（需要 root）"
  sudo mkdir -p "$HOST_MYAPP_HOME" "$HOST_CUBE_HOME" \
    "$HOST_DATA_DIR/pipeline/workspace" "$HOST_DATA_DIR/dataset" "$HOST_DATA_DIR/global"
  sudo ln -sfn "$ROOT_DIR" "$HOST_MYAPP_HOME/myapp"
  sudo ln -sfn "$ROOT_DIR/install/docker/kubeconfig" "$HOST_MYAPP_HOME/kubeconfig"
  sudo ln -sfn "$ROOT_DIR/aihub" "$HOST_CUBE_HOME/aihub"
  sudo chown -R "$USER" "$HOST_DATA_DIR/pipeline/workspace" "$HOST_DATA_DIR/dataset" "$HOST_DATA_DIR/global"
}

# G5-3: 后端翻译 po→mo 编译（Flask-Babel 运行时只认 .mo）。
# 幂等：任一非空 .po 比其 .mo 新、或 .mo 缺失才编译；空 po（无翻译内容）、无 pybabel、
# 或 po 无变更时跳过并 INFO 提示，不失败。
compile_translations() {
  local pybabel="$VENV_DIR/bin/pybabel" po mo changed=0
  [ -x "$pybabel" ] || { log "INFO: $pybabel 不存在，跳过 po→mo 编译（装 Flask-Babel 后才有 pybabel）"; return 0; }
  for po in "$ROOT_DIR"/myapp/translations/*/LC_MESSAGES/*.po; do
    [ -s "$po" ] || continue   # 空 po 骨架（无实际翻译内容）跳过，不触发重编
    mo="${po%.po}.mo"
    if [ ! -f "$mo" ] || [ "$po" -nt "$mo" ]; then
      changed=1
      break
    fi
  done
  if [ "$changed" = 0 ]; then
    log "INFO: 翻译 po 无变更（或为空骨架），跳过 po→mo 编译"
    return 0
  fi
  log "编译翻译 po→mo"
  (cd "$ROOT_DIR" && "$pybabel" compile -d myapp/translations) || die "pybabel compile 失败"
}

dev_install() {
  prepare_host_paths
  ensure_venv
  verify_venv_deps
  compile_translations
  mkdir -p "$ROOT_DIR/install/docker/kubeconfig"
  [ -e "$ROOT_DIR/install/docker/kubeconfig/dev-kubeconfig" ] \
    || : > "$ROOT_DIR/install/docker/kubeconfig/dev-kubeconfig"
  verify_host_paths
  warn_if_kubeconfig_empty
  load_env_file "$ENV_LOCAL_FILE"
  derive_backend_env
  log "建库"
  run_in_repo "$VENV_DIR/bin/python" myapp/create_db.py
  log "数据库迁移"
  run_in_repo "$VENV_DIR/bin/python" myapp/bin/myapp db upgrade
  log "创建 admin 用户"
  run_in_repo "$VENV_DIR/bin/python" myapp/bin/myapp fab create-admin \
    --username admin --firstname admin --lastname admin --email admin@tencent.com --password admin
  log "装载种子数据 myapp/init"
  run_in_repo "$VENV_DIR/bin/python" myapp/bin/myapp init
  log "数据初始化完成；执行 ./run.sh dev start 启动"
}

# 三个前端都装依赖；vision / visionPlus 构建到 myapp/static/appbuilder 下，流水线页面才能打开。
dev_build_frontends() {
  log "安装主前端依赖 myapp/frontend"
  (cd "$ROOT_DIR/myapp/frontend" && npm install)
  log "安装并构建 vision（机器学习流水线页面）"
  (cd "$ROOT_DIR/myapp/vision" && npm install && npm run build)
  log "安装并构建 visionPlus（数据 ETL 流水线页面）"
  (cd "$ROOT_DIR/myapp/visionPlus" && yarn install --frozen-lockfile && npm run build)
  verify_frontend_output "$VISION_OUT" "vision"
  verify_frontend_output "$VISION_PLUS_OUT" "visionPlus"
}

dev_build() {
  require_cmd npm yarn
  acquire_frontend_build_lock
  dev_build_frontends
}

# ---------- 本地开发：进程 ----------

# 进程还活着、且工作目录是期望目录（防止 pid 被别的进程复用）。
pid_alive() {
  local pid=$1 dir=$2
  kill -0 "$pid" 2>/dev/null || return 1
  [ ! -d "/proc/$pid" ] || [ "$(readlink -f "/proc/$pid/cwd" 2>/dev/null)" = "$(readlink -f "$dir")" ]
}

# 打印正在运行的服务 pid；没在跑时返回 1。
dev_service_pid() {
  local name=$1 dir=$2 pidfile="$DEV_RUNTIME_DIR/$1.pid" pid
  [ -f "$pidfile" ] || return 1
  pid=$(cat "$pidfile")
  pid_alive "$pid" "$dir" || return 1
  printf '%s\n' "$pid"
}

# 独立会话后台启动，pid 记到文件；停止时按进程组整组结束。
start_dev_service() {
  local name=$1 dir=$2 logfile="$DEV_RUNTIME_DIR/$1.log"
  shift 2
  # 后端启动时会打印数据库连接串（含口令），日志文件只给属主读写。
  (umask 077 && : > "$logfile")
  chmod 600 "$logfile"
  setsid bash -c 'cd "$1" && shift && exec "$@"' _ "$dir" "$@" > "$logfile" 2>&1 &
  printf '%s\n' "$!" > "$DEV_RUNTIME_DIR/$name.pid"
  log "$name 已启动（pid $!），日志: $logfile"
}

# 等服务就绪：后端看 /health，dev server 看端口。进程中途退出就把日志尾部打出来。
wait_dev_service() {
  local name=$1 dir=$2 port=$3 mode=$4 logfile="$DEV_RUNTIME_DIR/$1.log" waited=0 st=0
  while [ "$waited" -lt 300 ]; do
    dev_service_pid "$name" "$dir" >/dev/null \
      || { tail -n 30 "$logfile" >&2; die "$name 启动失败，日志: $logfile"; }
    case "$mode" in
      health)
        if curl -fsS -o /dev/null "http://127.0.0.1:$port/health" 2>/dev/null; then
          return 0
        fi
        ;;
      port)
        st=0
        port_in_use "$port" || st=$?
        if [ "$st" -eq 2 ]; then
          log "无法判断端口是否被占用（ss 不可用），不等待 $name 就绪"
          return 0
        fi
        if [ "$st" -eq 0 ]; then
          return 0
        fi
        ;;
    esac
    sleep 2
    waited=$((waited + 2))
  done
  die "$name 在 300 秒内没有就绪（端口 $port），日志: $logfile"
}

dev_start_vision() {
  local name=$1 dir=$2 port=$3
  if dev_service_pid "$name" "$dir" >/dev/null; then
    log "$name dev server 已在运行"
    return
  fi
  [ -d "$dir/node_modules" ] || die "缺少 $dir/node_modules，先执行 ./run.sh dev build"
  check_port_free "$port" "$name dev server"
  start_dev_service "$name" "$dir" \
    env PORT="$port" PROXY_TARGET="http://localhost:$BACKEND_PORT" npm run dev
  wait_dev_service "$name" "$dir" "$port" port
  printf '%-15s http://localhost:%s/\n' "$name（热更新）:" "$port"
}

dev_start() {
  local start_frontend=1 with_vision=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --no-frontend) start_frontend=0 ;;
      --with-vision) with_vision=1 ;;
      *) die "dev start 不认识参数: $1" ;;
    esac
    shift
  done

  require_cmd setsid curl
  [ -x "$VENV_DIR/bin/python" ] || die "缺少 $VENV_DIR，先执行 ./run.sh dev install"
  verify_host_paths
  warn_if_kubeconfig_empty
  load_env_file "$ENV_LOCAL_FILE"
  derive_backend_env
  mkdir -p "$DEV_RUNTIME_DIR"

  if dev_service_pid backend "$ROOT_DIR" >/dev/null; then
    log "后端已在运行（pid $(dev_service_pid backend "$ROOT_DIR")）"
  else
    check_port_free "$BACKEND_PORT" "后端"
    start_dev_service backend "$ROOT_DIR" \
      env FLASK_APP=myapp:app PYTHONPATH="$ROOT_DIR" \
      "$VENV_DIR/bin/python" -m flask run --debug --with-threads --host 0.0.0.0 --port "$BACKEND_PORT"
    wait_dev_service backend "$ROOT_DIR" "$BACKEND_PORT" health
  fi

  if [ "$with_vision" = 1 ]; then
    dev_start_vision vision "$ROOT_DIR/myapp/vision" "$VISION_DEV_PORT"
    dev_start_vision visionPlus "$ROOT_DIR/myapp/visionPlus" "$VISION_PLUS_DEV_PORT"
  fi

  printf '后端:           http://localhost:%s/\n' "$BACKEND_PORT"
  printf '后端日志:       ./run.sh dev logs backend\n'
  if [ "$start_frontend" = 1 ]; then
    printf '前端（热更新）: http://localhost:%s/frontend/\n' "$FRONTEND_DEV_PORT"
    printf '首次登录:       http://localhost:%s/login?username=admin&login_url=http://localhost:%s/frontend/\n' \
      "$FRONTEND_DEV_PORT" "$FRONTEND_DEV_PORT"
    check_port_free "$FRONTEND_DEV_PORT" "前端 dev server"
    (cd "$ROOT_DIR/myapp/frontend" && PROXY_TARGET="http://localhost:$BACKEND_PORT" npm run start)
  else
    log "后端在后台运行；执行 ./run.sh dev stop 停止"
  fi
}

dev_stop() {
  local name dir pidfile pid waited
  for name in backend vision visionPlus; do
    case "$name" in
      backend) dir=$ROOT_DIR ;;
      *) dir=$ROOT_DIR/myapp/$name ;;
    esac
    pidfile="$DEV_RUNTIME_DIR/$name.pid"
    [ -f "$pidfile" ] || continue
    pid=$(cat "$pidfile")
    if pid_alive "$pid" "$dir"; then
      if kill -- -"$pid" 2>/dev/null; then
        log "已停止 $name（pid $pid）"
      else
        log "$name（pid $pid）已经不在了"
      fi
      for waited in 1 2 3 4 5 6 7 8 9 10; do
        pid_alive "$pid" "$dir" || break
        sleep 0.5
      done
    fi
    rm -f "$pidfile"
  done
}

dev_status() {
  local name dir port pid
  for name in backend vision visionPlus; do
    case "$name" in
      backend) dir=$ROOT_DIR; port=$BACKEND_PORT ;;
      vision) dir=$ROOT_DIR/myapp/vision; port=$VISION_DEV_PORT ;;
      *) dir=$ROOT_DIR/myapp/visionPlus; port=$VISION_PLUS_DEV_PORT ;;
    esac
    if pid=$(dev_service_pid "$name" "$dir"); then
      printf '%-12s http://localhost:%-6s 运行中（pid %s）\n' "$name" "$port" "$pid"
    else
      printf '%-12s http://localhost:%-6s 未运行\n' "$name" "$port"
    fi
  done
}

dev_logs() {
  local name=${1:-backend} logfile="$DEV_RUNTIME_DIR/${1:-backend}.log"
  [ -f "$logfile" ] || die "没有 $name 的日志: $logfile"
  tail -f "$logfile"
}

# ---------- 生产 ----------

# 三个前端都构建到 myapp/static/appbuilder 下；distChat 备份后无论成败都会恢复。
build_frontends() {
  acquire_frontend_build_lock
  log "node $(node -v) / npm $(npm -v) / yarn $(yarn -v)"
  backup_distchat
  trap 'restore_distchat' EXIT
  log "构建主前端 myapp/frontend"
  (cd "$ROOT_DIR/myapp/frontend" && npm ci && npm run build)
  log "构建机器学习流水线前端 myapp/vision"
  (cd "$ROOT_DIR/myapp/vision" && npm ci && npm run build)
  log "构建数据 ETL 流水线前端 myapp/visionPlus"
  (cd "$ROOT_DIR/myapp/visionPlus" && yarn install --frozen-lockfile && npm run build)
  restore_distchat
}

prod_build() {
  local skip_frontend=0 arg
  for arg in "$@"; do
    case "$arg" in
      --skip-frontend-build) skip_frontend=1 ;;
      *) die "prod build 不认识参数: $arg" ;;
    esac
  done

  require_cmd docker
  require_docker

  local backend frontend frontend_base
  backend=$(backend_image)
  frontend=$(frontend_image)
  frontend_base="$frontend-base"

  if [ "$skip_frontend" = 1 ]; then
    log "警告: 已跳过前端构建，前端镜像用的是工作区现有产物（$FRONTEND_OUT、$VISION_OUT、$VISION_PLUS_OUT）"
  else
    require_cmd node npm yarn
    build_frontends
  fi

  verify_frontend_output "$FRONTEND_OUT" "主前端"
  verify_frontend_output "$VISION_OUT" "vision"
  verify_frontend_output "$VISION_PLUS_OUT" "visionPlus"

  # G5-3: 编译 po→mo 并随 COPY myapp 进后端镜像（.mo 被 .gitignore，只在构建期生成）
  compile_translations

  log "构建后端镜像 $backend"
  docker build --network=host -f "$BACKEND_DOCKERFILE" -t "$backend" "$ROOT_DIR"
  verify_backend_deps "$backend"

  log "构建前端 nginx 镜像 $frontend_base"
  docker build --network=host -f "$FRONTEND_DOCKERFILE" -t "$frontend_base" "$ROOT_DIR"

  log "品牌化，产出 $frontend"
  docker build --network=host -f "$BRAND_DOCKERFILE" --build-arg BASE_IMAGE="$frontend_base" \
    -t "$frontend" "$ROOT_DIR/dev/common"

  log "自检镜像内容"
  verify_frontend_image "$frontend"

  log "完成"
  printf '后端镜像: %s\n前端镜像: %s\n' "$backend" "$frontend"
  if [ "$skip_frontend" = 0 ]; then
    cat <<'EOF'
提示: 前端产物已写回工作区。myapp/static/appbuilder/frontend 被 .gitignore 忽略，其中带内容 hash 的
      bundle 是强制入库的，重建后 git 会显示旧文件被删除；发布前请确认并按需 git add -f。
EOF
  fi
}

prod_push() {
  [ -n "${IMAGE_REGISTRY:-}" ] \
    || die "prod push 必须显式设置 IMAGE_REGISTRY（不会默认推送到 $DEFAULT_REGISTRY）"
  require_cmd docker
  require_docker

  local backend frontend tag
  backend=$(backend_image)
  frontend=$(frontend_image)
  tag=$(image_tag)
  docker image inspect "$backend" "$frontend" >/dev/null 2>&1 \
    || die "本地没有镜像 $backend 或 $frontend，请先执行: IMAGE_REGISTRY=$IMAGE_REGISTRY ./run.sh prod build"

  log "推送 $backend"
  docker push "$backend"
  log "推送 $frontend"
  docker push "$frontend"

  cat <<EOF
推送完成。k8s 部署（run.sh 不操作集群）：
  编辑 install/kubernetes/cube/overlays/kustomization.yml 的 images[]：
    - name: ccr.ccs.tencentyun.com/cube-studio/kubeflow-dashboard
      newName: ${IMAGE_REGISTRY}/kubeflow-dashboard
      newTag: ${tag}
    - name: ccr.ccs.tencentyun.com/cube-studio/kubeflow-dashboard-frontend
      newName: ${IMAGE_REGISTRY}/kubeflow-dashboard-frontend
      newTag: ${tag}
  然后 kubectl apply -k install/kubernetes/cube/overlays
注意: k8s 用 configmap kubeflow-dashboard-config 覆盖镜像里的 config.py / project.py / entrypoint.sh，
      镜像内的同名文件改动不会生效，需同步 install/kubernetes/cube/overlays/config/。
EOF
}

# ---------- example build（示例库镜像族）----------

EXAMPLE_ALL_GROUPS="notebook serving nni theia pipeline"

example_group_valid() {
  case "$1" in
    notebook|serving|nni|theia|pipeline) return 0 ;;
    *) return 1 ;;
  esac
}

# registry 语义与 prod 一致：IMAGE_REGISTRY 设了推该仓库；未设用上游名只本地构建
example_registry_mode() {
  if [ -n "${IMAGE_REGISTRY:-}" ]; then
    echo "hub=$IMAGE_REGISTRY push=1"
  else
    echo "hub=$DEFAULT_REGISTRY push=0"
  fi
}

example_groups_expand() {
  local groups=("$@") g
  [ ${#groups[@]} -eq 0 ] && groups=(notebook serving nni theia pipeline)
  for g in "${groups[@]}"; do
    example_group_valid "$g" \
      || die "example build 不认识族: $g（可用族: $EXAMPLE_ALL_GROUPS）"
  done
  echo "${groups[*]}"
}

example_images() {
  case "$1" in
    notebook)
      cat <<'EOF'
notebook:jupyter-ubuntu-cpu-conda-$TARGETARCH                 images/jupyter-notebook/Dockerfile-ubuntu-conda（FROM ubuntu:20.04）
notebook:jupyter-ubuntu-gpu-conda-$TARGETARCH                 images/jupyter-notebook/Dockerfile-ubuntu-conda（FROM cuda11.8）
notebook:jupyter-ubuntu-gpu-conda-12.1.0-cudnn8-$TARGETARCH   images/jupyter-notebook/Dockerfile-ubuntu-conda（FROM cuda12.1）
notebook:jupyter-conda-claude                                 images/jupyter-notebook/Dockerfile-claude（叠加 cpu-conda）
EOF
      ;;
    serving)
      echo "tfserving:20 个 tag              images/serving/tfserving（FROM tensorflow/serving）"
      echo "torchserve:6 个 tag              images/serving/torchserver（FROM pytorch/torchserve）"
      echo "tritonserver:5 个 tag            images/serving/triton-server（FROM nvcr.io/nvidia）"
      echo "llm-safety-stream-server:v1      images/serving/llm-safe-stream"
      ;;
    nni) echo "nni:20250601                     images/nni/Dockerfile" ;;
    theia)
      cat <<'EOF'
theia-python:latest                images/theia/Dockerfile-cpu-theia
notebook:vscode-ubuntu-node-base   images/theia/Dockerfile-node-base
notebook:vscode-ubuntu-gpu-theia   images/theia/Dockerfile-gpu-theia
notebook:vscode-ubuntu-cpu-base    images/theia/Dockerfile-cpu-base
notebook:vscode-ubuntu-gpu-base    images/theia/Dockerfile-gpu-base
EOF
      ;;
    pipeline)
      cat <<'EOF'
colossalai:cuda-11.3-rdma-python3.9-pytorch1.12-colossalai-0.3.1   myapp/example/pipeline/colossalai
kaldi:gpu-ubuntu18.04-cuda10.0-2023-05-08                          myapp/example/pipeline/kaldi
EOF
      ;;
  esac
}

example_list_all() {
  local g
  for g in $EXAMPLE_ALL_GROUPS; do
    echo "== $g =="
    example_images "$g"
  done
}

example_build() {
  local groups mode hub push g s
  groups=$(example_groups_expand "$@")
  require_cmd docker
  require_docker
  mode=$(example_registry_mode)
  hub=${mode#hub=}; hub=${hub%% *}
  push=${mode##*push=}
  # 各族 build.sh 约定：HUBHOST=目标仓库，PUSH=1 推送/0 只构建
  export HUBHOST="$hub" PUSH="$push"
  local push_desc="否"
  [ "$push" = 1 ] && push_desc="是"
  log "示例库镜像构建（仓库: $hub，推送: $push_desc）"
  for g in $groups; do
    log "== 族 $g =="
    case "$g" in
      notebook)
        bash "$ROOT_DIR/images/jupyter-notebook/build.sh" \
          || log "警告: notebook 族构建失败"
        ;;
      serving)
        for s in tfserving torchserver triton-server llm-safe-stream; do
          bash "$ROOT_DIR/images/serving/$s/build.sh" \
            || log "警告: serving/$s 构建失败"
        done
        ;;
      nni)
        bash "$ROOT_DIR/images/nni/build.sh" || log "警告: nni 族构建失败"
        ;;
      theia)
        bash "$ROOT_DIR/images/theia/build.sh" || log "警告: theia 族构建失败"
        ;;
      pipeline)
        bash "$ROOT_DIR/myapp/example/pipeline/build.sh" \
          || log "警告: pipeline 族构建失败"
        ;;
    esac
  done
  log "example build 完成（清单: ./run.sh example list）"
}

# ---------- 入口 ----------

main() {
  local env=${1:-}
  case "$env" in
    -h|--help|help) usage ;;
    "") usage; exit 1 ;;
    prod)
      case "${2:-}" in
        build) shift 2; prod_build "$@" ;;
        push)
          shift 2
          [ $# -eq 0 ] || die "prod push 不接受参数"
          prod_push
          ;;
        *) die "prod 的子命令: build | push" ;;
      esac
      ;;
    example)
      case "${2:-}" in
        build) shift 2; example_build "$@" ;;
        list)
          shift 2
          [ $# -eq 0 ] || die "example list 不接受参数"
          example_list_all
          ;;
        *) die "example 的子命令: build | list" ;;
      esac
      ;;
    dev)
      case "${2:-}" in
        install)
          shift 2
          [ $# -eq 0 ] || die "dev install 不接受参数"
          dev_install
          ;;
        build)
          shift 2
          [ $# -eq 0 ] || die "dev build 不接受参数"
          dev_build
          ;;
        start) shift 2; dev_start "$@" ;;
        stop)
          shift 2
          [ $# -eq 0 ] || die "dev stop 不接受参数"
          dev_stop
          ;;
        logs)
          shift 2
          [ $# -le 1 ] || die "dev logs 最多一个参数: backend | vision | visionPlus"
          dev_logs "$@"
          ;;
        status)
          shift 2
          [ $# -eq 0 ] || die "dev status 不接受参数"
          dev_status
          ;;
        *) die "dev 的子命令: install | build | start | stop | logs | status" ;;
      esac
      ;;
    *) die "未知命令: $env（./run.sh help 查看用法）" ;;
  esac
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  main "$@"
fi
