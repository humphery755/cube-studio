#!/usr/bin/env bash
# run.sh 的纯函数与守卫行为测试：不碰 docker、不联网、不改动仓库。
# 用法：bash tests/run_sh_test.sh

set -uo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
RUN_SH="$ROOT/run.sh"
TMP_ROOT=$(mktemp -d)
export ROOT RUN_SH TMP_ROOT
cleanup() {
  local f
  for f in "$TMP_ROOT"/runtime/*.pid; do
    [ -f "$f" ] || continue
    kill -- -"$(cat "$f")" 2>/dev/null
  done
  rm -rf "$TMP_ROOT"
}
trap cleanup EXIT

PASS=0
FAIL=0
SKIP=0

ok()   { PASS=$((PASS + 1)); printf 'ok   %s\n' "$1"; }
bad()  { FAIL=$((FAIL + 1)); printf 'FAIL %s\n     %s\n' "$1" "$2"; }
skip() { SKIP=$((SKIP + 1)); printf 'SKIP %s（%s）\n' "$1" "$2"; }

# 在子 shell 里 source run.sh 再执行一段脚本；结果放在 OUT（输出）和 CODE（退出码）。
run_snippet() {
  OUT=$(SNIPPET="$1" bash -c 'source "$RUN_SH" || exit 99; eval "$SNIPPET"' 2>&1)
  CODE=$?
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

# expect_output <用例名> <期望输出>
expect_output() {
  if [ "$CODE" -ne 0 ]; then
    bad "$1" "期望退出码 0，实际 $CODE；输出：$OUT"
  elif [ "$OUT" != "$2" ]; then
    bad "$1" "期望输出「$2」，实际「$OUT」"
  else
    ok "$1"
  fi
}

# expect_file_equals <用例名> <文件> <期望内容>
expect_file_equals() {
  local got
  got=$(cat "$2" 2>/dev/null)
  if [ "$got" != "$3" ]; then
    bad "$1" "期望「$3」，实际「$got」"
  else
    ok "$1"
  fi
}

free_port() {
  python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()'
}

# --- 语法 ---
if bash -n "$RUN_SH" 2>/dev/null; then
  ok "run.sh 语法正确"
else
  bad "run.sh 语法正确" "bash -n 失败，或 run.sh 不存在"
fi

# --- main ---
run_snippet 'main'
expect_code "无参数时打印用法并退出 1" 1 "prod build"

run_snippet 'main foo'
expect_code "未知命令退出 1" 1

# --- 镜像名 ---
run_snippet 'IMAGE_TAG=v1.2.3 image_tag'
expect_output "image_tag 使用 IMAGE_TAG" "v1.2.3"

run_snippet 'image_tag'
expect_output "image_tag 默认取 git describe" "$(git -C "$ROOT" describe --tags --always)"

run_snippet 'IMAGE_REGISTRY=r.example.com/cs IMAGE_TAG=v1 backend_image'
expect_output "backend_image 拼接仓库与 tag" "r.example.com/cs/kubeflow-dashboard:v1"

run_snippet 'IMAGE_REGISTRY=r.example.com/cs IMAGE_TAG=v1 frontend_image'
expect_output "frontend_image 拼接仓库与 tag" "r.example.com/cs/kubeflow-dashboard-frontend:v1"

# git 不可用时 image_tag 会 die，但它是在命令替换的子 shell 里；镜像名函数不能带着空 tag 返回 0。
run_snippet 'git() { return 1; }; unset IMAGE_TAG; backend_image'
expect_code "git 不可用时 backend_image 报错而不是返回空 tag" 1 "IMAGE_TAG"

run_snippet 'git() { return 1; }; unset IMAGE_TAG; frontend_image'
expect_code "git 不可用时 frontend_image 报错而不是返回空 tag" 1 "IMAGE_TAG"

# --- 前端产物校验 ---
mkdir -p "$TMP_ROOT/out-ok/static/js" "$TMP_ROOT/out-no-index/static/js" "$TMP_ROOT/out-no-bundle"
: > "$TMP_ROOT/out-ok/index.html"
: > "$TMP_ROOT/out-ok/static/js/main.abc123.js"
: > "$TMP_ROOT/out-no-index/static/js/main.abc123.js"
: > "$TMP_ROOT/out-no-bundle/index.html"

run_snippet 'verify_frontend_output "$TMP_ROOT/out-ok" "完整产物"'
expect_code "产物齐全时校验通过" 0

run_snippet 'verify_frontend_output "$TMP_ROOT/out-no-index" "缺 index"'
expect_code "缺 index.html 时校验失败" 1 "$TMP_ROOT/out-no-index"

run_snippet 'verify_frontend_output "$TMP_ROOT/out-no-bundle" "缺 bundle"'
expect_code "缺主 bundle 时校验失败" 1 "$TMP_ROOT/out-no-bundle"

# --- 前端构建互斥（flock）---
if ! command -v flock >/dev/null; then
  skip "前端构建互斥" "缺少 flock"
else
  LOCK_DIR="$TMP_ROOT/runtime-lock"
  export LOCK_DIR
  run_snippet 'DEV_RUNTIME_DIR="$LOCK_DIR"; acquire_frontend_build_lock; echo acquired'
  expect_output "锁空闲时前端构建可获取互斥锁" "acquired"

  # 另一个进程持锁时，第二个构建入口必须快速失败并给出明确提示
  bash -c '
    DEV_RUNTIME_DIR="$LOCK_DIR"
    exec {held}>"$DEV_RUNTIME_DIR/frontend-build.lock"
    flock -n "$held" || exit 90
    echo ready > "$LOCK_DIR/held.flag"
    exec sleep 30
  ' &
  HOLDER=$!
  for _ in $(seq 1 50); do
    [ -f "$LOCK_DIR/held.flag" ] && break
    sleep 0.1
  done
  run_snippet 'DEV_RUNTIME_DIR="$LOCK_DIR"; acquire_frontend_build_lock'
  expect_code "持锁时前端构建互斥锁被拒并提示" 1 "已有前端构建在进行"
  kill "$HOLDER" 2>/dev/null
  wait "$HOLDER" 2>/dev/null

  run_snippet 'DEV_RUNTIME_DIR="$LOCK_DIR"; acquire_frontend_build_lock; echo released'
  expect_output "持锁进程退出后可再次获取" "released"
fi

if awk '/^dev_build\(\)/,/^}/' "$RUN_SH" | grep -q acquire_frontend_build_lock \
   && awk '/^build_frontends\(\)/,/^}/' "$RUN_SH" | grep -q acquire_frontend_build_lock; then
  ok "dev_build 与 prod build_frontends 均先取互斥锁"
else
  bad "dev_build 与 prod build_frontends 均先取互斥锁" "构建入口未调用 acquire_frontend_build_lock"
fi

# --- 端口预检 ---
# ss 执行失败和「没有监听」必须分得开，否则会把查不到的端口当成空闲。
run_snippet 'ss() { return 1; }; check_port_free 12345 "测试监听"'
expect_code "ss 执行失败时跳过预检并说明" 0 "跳过"

if ! command -v ss >/dev/null || ! command -v python3 >/dev/null; then
  skip "端口预检" "缺少 ss 或 python3"
else
  BUSY_PORT=$(free_port)
  export BUSY_PORT
  python3 -m http.server "$BUSY_PORT" --bind 127.0.0.1 >/dev/null 2>&1 &
  SERVER_PID=$!
  for _ in $(seq 1 50); do
    ss -tlnH "sport = :$BUSY_PORT" 2>/dev/null | grep -q . && break
    sleep 0.1
  done
  run_snippet 'check_port_free "$BUSY_PORT" "测试监听"'
  expect_code "端口被占用时报错并指出端口" 1 "$BUSY_PORT"
  kill "$SERVER_PID" 2>/dev/null
  wait "$SERVER_PID" 2>/dev/null

  FREE_PORT=$(free_port)
  export FREE_PORT
  run_snippet 'check_port_free "$FREE_PORT" "测试监听"'
  expect_code "端口空闲时通过" 0
fi

# --- distChat 备份与恢复 ---
mkdir -p "$TMP_ROOT/distchat/sub"
echo index > "$TMP_ROOT/distchat/index.html"
echo asset > "$TMP_ROOT/distchat/sub/app.js"
# restore_distchat 结束时会删掉备份目录，所以对照物用备份前另存的一份。
run_snippet '
  DIST_CHAT="$TMP_ROOT/distchat"
  cp -a "$DIST_CHAT" "$TMP_ROOT/distchat-expected"
  backup_distchat
  bak="$DIST_CHAT_BACKUP"
  rm -rf "$DIST_CHAT"
  restore_distchat
  diff -r "$DIST_CHAT" "$TMP_ROOT/distchat-expected"
  [ -z "$DIST_CHAT_BACKUP" ] && [ ! -d "$bak" ]
'
expect_code "distChat 备份后恢复并清理备份目录" 0

# 构建中途失败时，EXIT trap 也要把 distChat 恢复回来（node/npm/yarn 换成必然失败的假命令）。
mkdir -p "$TMP_ROOT/fakebin-fail" "$TMP_ROOT/distchat-fail/sub"
printf '#!/bin/sh\ncase "$1" in -v) echo v0.0.0 ;; *) exit 1 ;; esac\n' > "$TMP_ROOT/fakebin-fail/node"
printf '#!/bin/sh\nexit 1\n' > "$TMP_ROOT/fakebin-fail/npm"
printf '#!/bin/sh\nexit 1\n' > "$TMP_ROOT/fakebin-fail/yarn"
chmod +x "$TMP_ROOT/fakebin-fail/node" "$TMP_ROOT/fakebin-fail/npm" "$TMP_ROOT/fakebin-fail/yarn"
echo index > "$TMP_ROOT/distchat-fail/index.html"
echo asset > "$TMP_ROOT/distchat-fail/sub/app.js"
cp -a "$TMP_ROOT/distchat-fail" "$TMP_ROOT/distchat-fail-expected"
run_snippet '
  PATH="$TMP_ROOT/fakebin-fail:$PATH"
  DIST_CHAT="$TMP_ROOT/distchat-fail"
  build_frontends
'
if [ "$CODE" -eq 1 ] && diff -r "$TMP_ROOT/distchat-fail" "$TMP_ROOT/distchat-fail-expected" >/dev/null 2>&1; then
  ok "前端构建失败时 distChat 仍被恢复"
else
  bad "前端构建失败时 distChat 仍被恢复" "期望退出码 1，实际 $CODE；输出：$OUT"
fi

# --- prod 守卫 ---
run_snippet 'require_docker() { :; }; unset IMAGE_REGISTRY; prod_push'
expect_code "prod push 未设 IMAGE_REGISTRY 时报错" 1 "IMAGE_REGISTRY"

run_snippet '
  require_docker() { :; }
  IMAGE_TAG=test
  FRONTEND_OUT="$TMP_ROOT/empty-frontend"
  VISION_OUT="$TMP_ROOT/empty-vision"
  VISION_PLUS_OUT="$TMP_ROOT/empty-vision-plus"
  prod_build --skip-frontend-build
'
expect_code "prod build 在产物缺失时失败且不碰 docker" 1 "$TMP_ROOT/empty-frontend"

run_snippet 'require_docker() { :; }; prod_build --bogus'
expect_code "prod build 遇到未知参数时报错" 1

# 自检容器失败时，脚本自己必须报错，不能只留一个退出码 1。
run_snippet '
  docker() { echo "缺少 /data/web/frontend/index.html" >&2; return 1; }
  verify_frontend_image someimage
'
expect_code "镜像自检失败时报错" 1 "自检失败"

# --- 依赖比对 ---
printf 'Flask==2.3.3\nflask-appbuilder==4.3.7   # 应用构建库\n\nFlask-SQLAlchemy==2.5.1\n' > "$TMP_ROOT/req.txt"
printf 'Flask==2.3.3\nFlask_AppBuilder==4.3.7\nflask.sqlalchemy==2.5.1\n' > "$TMP_ROOT/freeze-ok"
printf 'Flask==2.3.3\nflask.sqlalchemy==2.5.1\n' > "$TMP_ROOT/freeze-missing"
printf 'Flask==2.2.0\nFlask_AppBuilder==4.3.7\nflask.sqlalchemy==2.5.1\n' > "$TMP_ROOT/freeze-mismatch"
printf 'foo>=1\n' > "$TMP_ROOT/req-bad.txt"

run_snippet 'compare_requirements "$TMP_ROOT/req.txt" "$(cat "$TMP_ROOT/freeze-ok")"'
expect_code "依赖齐全时比对通过（包名大小写与分隔符归一）" 0

run_snippet 'compare_requirements "$TMP_ROOT/req.txt" "$(cat "$TMP_ROOT/freeze-missing")"'
expect_code "缺包时比对失败" 1 "缺少 flask-appbuilder==4.3.7"

run_snippet 'compare_requirements "$TMP_ROOT/req.txt" "$(cat "$TMP_ROOT/freeze-mismatch")"'
expect_code "版本不符时比对失败" 1 "实际是 2.2.0"

run_snippet 'compare_requirements "$TMP_ROOT/req-bad.txt" "$(cat "$TMP_ROOT/freeze-ok")"'
expect_code "requirements 含无法比对的形式时报错" 1 "第 1 行"

run_snippet '
  REQUIREMENTS_FILE="$TMP_ROOT/req.txt"
  docker() { cat "$TMP_ROOT/freeze-ok"; }
  verify_backend_deps someimage
'
expect_code "后端镜像依赖齐全时核对通过" 0

run_snippet '
  REQUIREMENTS_FILE="$TMP_ROOT/req.txt"
  docker() { cat "$TMP_ROOT/freeze-missing"; }
  verify_backend_deps someimage
'
expect_code "后端镜像缺包时报错" 1 "flask-appbuilder==4.3.7"

run_snippet '
  REQUIREMENTS_FILE="$TMP_ROOT/req.txt"
  docker() { cat "$TMP_ROOT/freeze-mismatch"; }
  verify_backend_deps someimage
'
expect_code "后端镜像版本不符时报错" 1 "实际是 2.2.0"

run_snippet '
  REQUIREMENTS_FILE="$TMP_ROOT/req.txt"
  docker() { return 1; }
  verify_backend_deps someimage
'
expect_code "读不到镜像依赖时报错" 1 "pip list"

run_snippet '
  REQUIREMENTS_FILE="$TMP_ROOT/req-bad.txt"
  docker() { cat "$TMP_ROOT/freeze-ok"; }
  verify_backend_deps someimage
'
expect_code "镜像核对遇到无法比对的 requirements 时报错" 1 "第 1 行"

# --- .env.local ---
cat > "$TMP_ROOT/env-basic" <<'EOF'
# 注释行
export MYSQL_URL=127.0.0.1:3306
MYSQL_USER=root
MYSQL_PASSWD='p@ss:w/rd'
REDIS_URL=redis://:secret@r.internal:6380/1
QUOTED="a b"
EOF
run_snippet '
  load_env_file "$TMP_ROOT/env-basic"
  derive_backend_env
  printf "%s\n%s\n%s\n%s\n%s\n%s\n" "$MYSQL_SERVICE" "$REDIS_HOST" "$REDIS_PORT" "$REDIS_PASSWORD" "$ENVIRONMENT" "$QUOTED"
'
expect_output "从 .env.local 转出后端环境变量" "$(printf 'mysql+pymysql://root:p%%40ss%%3Aw%%2Frd@127.0.0.1:3306/kubeflow?charset=utf8mb4\nr.internal\n6380\nsecret\nDEV\na b')"

cat > "$TMP_ROOT/env-dsn" <<'EOF'
MYSQL_URL=mysql://db.internal:3307/cubeprod
MYSQL_USER=cube
MYSQL_PASSWD=pw
REDIS_URL=redis://127.0.0.1:6379
EOF
run_snippet '
  load_env_file "$TMP_ROOT/env-dsn"
  derive_backend_env
  printf "%s|%s|%s|%s\n" "$MYSQL_SERVICE" "$REDIS_HOST" "$REDIS_PORT" "$REDIS_PASSWORD"
'
expect_output "MYSQL_URL 带 scheme、端口和库名" "mysql+pymysql://cube:pw@db.internal:3307/cubeprod?charset=utf8mb4|127.0.0.1|6379|"

printf 'MYSQL_URL=127.0.0.1:3306\n' > "$TMP_ROOT/env-missing-key"
run_snippet 'load_env_file "$TMP_ROOT/env-missing-key"; derive_backend_env'
expect_code "缺 MYSQL_USER 时报错" 1 "MYSQL_USER"

run_snippet 'load_env_file "$TMP_ROOT/env-none"'
expect_code ".env.local 不存在时报错" 1 "$TMP_ROOT/env-none"

printf 'MYSQL_URL=127.0.0.1:3306\nnot a key value\n' > "$TMP_ROOT/env-bad-line"
run_snippet 'load_env_file "$TMP_ROOT/env-bad-line"'
expect_code ".env.local 格式错误时报出行号" 1 "第 2 行"

printf 'PATH=/x\n' > "$TMP_ROOT/env-danger"
run_snippet 'load_env_file "$TMP_ROOT/env-danger"'
expect_code ".env.local 不允许覆盖 PATH" 1 "PATH"

# --- 宿主路径 ---
mkdir -p "$TMP_ROOT/host/data/pipeline/workspace" "$TMP_ROOT/host/data/dataset" "$TMP_ROOT/host/data/global" \
  "$TMP_ROOT/host/home" "$TMP_ROOT/host/cube" "$TMP_ROOT/repo/aihub" "$TMP_ROOT/repo/install/docker/kubeconfig" \
  "$TMP_ROOT/repo/myapp/vision/node_modules" "$TMP_ROOT/repo/myapp/visionPlus/node_modules" "$TMP_ROOT/repo/myapp/frontend"
ln -s "$TMP_ROOT/repo" "$TMP_ROOT/host/home/myapp"
ln -s "$TMP_ROOT/repo/install/docker/kubeconfig" "$TMP_ROOT/host/home/kubeconfig"
ln -s "$TMP_ROOT/repo/aihub" "$TMP_ROOT/host/cube/aihub"

run_snippet '
  ROOT_DIR="$TMP_ROOT/repo"
  HOST_DATA_DIR="$TMP_ROOT/host/data"
  HOST_MYAPP_HOME="$TMP_ROOT/host/home"
  HOST_CUBE_HOME="$TMP_ROOT/host/cube"
  verify_host_paths
'
expect_code "宿主路径齐全时通过" 0

run_snippet '
  ROOT_DIR="$TMP_ROOT/repo"
  HOST_DATA_DIR="$TMP_ROOT/host-missing/data"
  HOST_MYAPP_HOME="$TMP_ROOT/host/home"
  HOST_CUBE_HOME="$TMP_ROOT/host/cube"
  verify_host_paths
'
expect_code "数据目录缺失时报错并给出命令" 1 "sudo mkdir"

run_snippet '
  ROOT_DIR="$TMP_ROOT/repo"
  HOST_DATA_DIR="$TMP_ROOT/host/data"
  HOST_MYAPP_HOME="$TMP_ROOT/host-wrong/home"
  HOST_CUBE_HOME="$TMP_ROOT/host/cube"
  verify_host_paths
'
expect_code "myapp 符号链接不对时报错并给出命令" 1 "sudo ln"

run_snippet 'ROOT_DIR="$TMP_ROOT/kube-root-empty"; warn_if_kubeconfig_empty'
expect_code "dev-kubeconfig 为空时警告需要 k8s 的功能不可用" 0 "dev-kubeconfig 为空"

# --- 宿主路径准备：只补缺的 ---
# sudo 换成记录调用的桩；路径齐全时不该调用 sudo。
: > "$TMP_ROOT/sudo-calls"
run_snippet '
  ROOT_DIR="$TMP_ROOT/repo"
  HOST_DATA_DIR="$TMP_ROOT/host/data"
  HOST_MYAPP_HOME="$TMP_ROOT/host/home"
  HOST_CUBE_HOME="$TMP_ROOT/host/cube"
  sudo() { printf "%s\n" "$*" >> "$TMP_ROOT/sudo-calls"; }
  prepare_host_paths
'
expect_code "宿主路径已就绪时准备步骤通过" 0
expect_file_equals "宿主路径已就绪时没有 sudo 调用" "$TMP_ROOT/sudo-calls" ""

: > "$TMP_ROOT/sudo-calls"
run_snippet '
  ROOT_DIR="$TMP_ROOT/repo"
  HOST_DATA_DIR="$TMP_ROOT/host-missing/data"
  HOST_MYAPP_HOME="$TMP_ROOT/host/home"
  HOST_CUBE_HOME="$TMP_ROOT/host/cube"
  sudo() { printf "%s\n" "$*" >> "$TMP_ROOT/sudo-calls"; }
  prepare_host_paths
'
expect_code "宿主路径缺失时用 sudo 补齐" 0
expect_file_equals "sudo 命令用 ROOT_DIR，且只 chown 三个叶子目录" "$TMP_ROOT/sudo-calls" \
  "$(printf 'mkdir -p %s %s %s/pipeline/workspace %s/dataset %s/global\nln -sfn %s %s/myapp\nln -sfn %s/install/docker/kubeconfig %s/kubeconfig\nln -sfn %s/aihub %s/aihub\nchown -R %s %s/pipeline/workspace %s/dataset %s/global' \
    "$TMP_ROOT/host/home" "$TMP_ROOT/host/cube" \
    "$TMP_ROOT/host-missing/data" "$TMP_ROOT/host-missing/data" "$TMP_ROOT/host-missing/data" \
    "$TMP_ROOT/repo" "$TMP_ROOT/host/home" \
    "$TMP_ROOT/repo" "$TMP_ROOT/host/home" \
    "$TMP_ROOT/repo" "$TMP_ROOT/host/cube" \
    "$USER" "$TMP_ROOT/host-missing/data" "$TMP_ROOT/host-missing/data" "$TMP_ROOT/host-missing/data")"

run_snippet '
  ROOT_DIR="$TMP_ROOT/repo"
  HOST_DATA_DIR="$TMP_ROOT/host-missing/data"
  HOST_MYAPP_HOME="$TMP_ROOT/host/home"
  HOST_CUBE_HOME="$TMP_ROOT/host/cube"
  sudo() { return 1; }
  prepare_host_paths
'
expect_code "sudo 失败时准备步骤中止" 1

mkdir -p "$TMP_ROOT/kube-root-full/install/docker/kubeconfig"
echo "apiVersion: v1" > "$TMP_ROOT/kube-root-full/install/docker/kubeconfig/dev-kubeconfig"
run_snippet 'ROOT_DIR="$TMP_ROOT/kube-root-full"; warn_if_kubeconfig_empty'
if [ "$CODE" -eq 0 ] && [[ "$OUT" != *"dev-kubeconfig 为空"* ]]; then
  ok "dev-kubeconfig 有内容时不警告"
else
  bad "dev-kubeconfig 有内容时不警告" "退出码 $CODE；输出：$OUT"
fi

# --- dev install ---
# python / uv 换成假命令：记录初始化步骤的调用顺序。
mkdir -p "$TMP_ROOT/fake-venv/bin" "$TMP_ROOT/fakebin-uv"
cat > "$TMP_ROOT/fake-venv/bin/python" <<'EOF'
#!/bin/sh
case "$1" in
  -c) echo 3.11 ;;
  -m) exec sleep 60 ;;
  *) printf 'python %s\n' "$*" >> "$TMP_ROOT/init-calls" ;;
esac
exit 0
EOF
cat > "$TMP_ROOT/fakebin-uv/uv" <<'EOF'
#!/bin/sh
[ "$1" = pip ] && [ "$2" = list ] && cat "$TMP_ROOT/freeze-ok"
exit 0
EOF
chmod +x "$TMP_ROOT/fake-venv/bin/python" "$TMP_ROOT/fakebin-uv/uv"
: > "$TMP_ROOT/init-calls"
run_snippet '
  PATH="$TMP_ROOT/fakebin-uv:$PATH"
  ROOT_DIR="$TMP_ROOT/repo"
  VENV_DIR="$TMP_ROOT/fake-venv"
  ENV_LOCAL_FILE="$TMP_ROOT/env-dsn"
  REQUIREMENTS_FILE="$TMP_ROOT/req.txt"
  prepare_host_paths() { :; }
  verify_host_paths() { :; }
  warn_if_kubeconfig_empty() { :; }
  dev_install
'
if [ "$CODE" -ne 0 ]; then
  bad "dev install 依次建库、迁移、建 admin、装种子" "期望退出码 0，实际 $CODE；输出：$OUT"
else
  expect_file_equals "dev install 依次建库、迁移、建 admin、装种子" "$TMP_ROOT/init-calls" \
    "$(printf 'python myapp/create_db.py\npython myapp/bin/myapp db upgrade\npython myapp/bin/myapp fab create-admin --username admin --firstname admin --lastname admin --email admin@tencent.com --password admin\npython myapp/bin/myapp init')"
fi

# --- dev build 的前端步骤 ---
# npm / yarn 换成记录调用的假命令，产物写在临时工作区，不碰仓库。
FAKE_ROOT="$TMP_ROOT/fake-root"
mkdir -p "$FAKE_ROOT/myapp/frontend" "$FAKE_ROOT/myapp/vision" "$FAKE_ROOT/myapp/visionPlus" \
  "$FAKE_ROOT/myapp/static/appbuilder" "$TMP_ROOT/fakebin-fe"
cat > "$TMP_ROOT/fakebin-fe/npm" <<'EOF'
#!/bin/sh
printf 'npm %s @ %s\n' "$*" "$(basename "$PWD")" >> "$TMP_ROOT/fe-calls"
[ -z "${FAKE_NO_OUTPUT:-}" ] || exit 0
case "$1" in
  run)
    case "$(basename "$PWD")" in
      vision) out="$FAKE_ROOT/myapp/static/appbuilder/vison" ;;
      visionPlus) out="$FAKE_ROOT/myapp/static/appbuilder/visonPlus" ;;
      *) exit 0 ;;
    esac
    mkdir -p "$out/static/js" && : > "$out/index.html" && : > "$out/static/js/main.fake.js"
    ;;
esac
exit 0
EOF
cat > "$TMP_ROOT/fakebin-fe/yarn" <<'EOF'
#!/bin/sh
printf 'yarn %s @ %s\n' "$*" "$(basename "$PWD")" >> "$TMP_ROOT/fe-calls"
exit 0
EOF
chmod +x "$TMP_ROOT/fakebin-fe/npm" "$TMP_ROOT/fakebin-fe/yarn"
export FAKE_ROOT
: > "$TMP_ROOT/fe-calls"
run_snippet '
  PATH="$TMP_ROOT/fakebin-fe:$PATH"
  ROOT_DIR="$FAKE_ROOT"
  VISION_OUT="$FAKE_ROOT/myapp/static/appbuilder/vison"
  VISION_PLUS_OUT="$FAKE_ROOT/myapp/static/appbuilder/visonPlus"
  dev_build_frontends
'
expect_file_equals "dev build 给三个前端装依赖并构建 vision / visionPlus" "$TMP_ROOT/fe-calls" \
  "$(printf 'npm install @ frontend\nnpm install @ vision\nnpm run build @ vision\nyarn install --frozen-lockfile @ visionPlus\nnpm run build @ visionPlus')"

: > "$TMP_ROOT/fe-calls"
# 第二次跑之前清掉上一次的产物，否则「构建没有产物」会被旧文件骗过。
rm -rf "$FAKE_ROOT/myapp/static/appbuilder/vison" "$FAKE_ROOT/myapp/static/appbuilder/visonPlus"
run_snippet '
  PATH="$TMP_ROOT/fakebin-fe:$PATH"
  export FAKE_NO_OUTPUT=1
  ROOT_DIR="$FAKE_ROOT"
  VISION_OUT="$FAKE_ROOT/myapp/static/appbuilder/vison"
  VISION_PLUS_OUT="$FAKE_ROOT/myapp/static/appbuilder/visonPlus"
  dev_build_frontends
'
expect_code "vision 构建没有产物时 dev build 失败" 1 "vision 产物缺少"

# --- dev start / dev stop ---
# 后端与流水线 dev server 用假 python / npm（sleep 代替真实进程），验证启动、重复启动与停止。
mkdir -p "$TMP_ROOT/fakebin-npm" "$TMP_ROOT/runtime"
cat > "$TMP_ROOT/fakebin-npm/npm" <<'EOF'
#!/bin/sh
printf 'npm %s @ %s PORT=%s PROXY_TARGET=%s\n' "$*" "$(basename "$PWD")" "${PORT:-}" "${PROXY_TARGET:-}" >> "$TMP_ROOT/npm-calls"
case "$*" in
  "run dev") echo $$ > "$TMP_ROOT/$(basename "$PWD").pid"; exec python3 -m http.server "$PORT" --bind 127.0.0.1 ;;
esac
exit 0
EOF
chmod +x "$TMP_ROOT/fakebin-npm/npm"
DEV_BACKEND_PORT=$(free_port)
export DEV_BACKEND_PORT
# vision/visionPlus 端口同样隔离：宿主机可能正跑着真实 dev server（3001/3002 被占），假服务撞真实端口会挂
VISION_DEV_PORT=$(free_port)
export VISION_DEV_PORT
VISION_PLUS_DEV_PORT=$(free_port)
export VISION_PLUS_DEV_PORT
DEV_COMMON='
  PATH="$TMP_ROOT/fakebin-npm:$PATH"
  ROOT_DIR="$TMP_ROOT/repo"
  VENV_DIR="$TMP_ROOT/fake-venv"
  ENV_LOCAL_FILE="$TMP_ROOT/env-dsn"
  DEV_RUNTIME_DIR="$TMP_ROOT/runtime"
  BACKEND_PORT="$DEV_BACKEND_PORT"
  VISION_DEV_PORT="$VISION_DEV_PORT"
  VISION_PLUS_DEV_PORT="$VISION_PLUS_DEV_PORT"
  verify_host_paths() { :; }
  warn_if_kubeconfig_empty() { :; }
  curl() { return 0; }
'
run_snippet "$DEV_COMMON"$'\n  dev_start --bogus'
expect_code "dev start 遇到未知参数时报错" 1

run_snippet "$DEV_COMMON"$'\n  dev_start --no-frontend'
expect_code "dev start 起后端并返回" 0
BACKEND_PID=$(cat "$TMP_ROOT/runtime/backend.pid" 2>/dev/null)
if [ -n "$BACKEND_PID" ] && kill -0 "$BACKEND_PID" 2>/dev/null; then
  ok "后端进程在后台运行"
else
  bad "后端进程在后台运行" "pid 文件内容：${BACKEND_PID:-空}"
fi

# 后端启动时会打印数据库连接串（含口令），日志文件不能是全员可读。
if [ "$(ls -l "$TMP_ROOT/runtime/backend.log" 2>/dev/null | cut -c1-10)" = "-rw-------" ]; then
  ok "后端日志文件只有属主可读写"
else
  bad "后端日志文件只有属主可读写" "权限：$(ls -l "$TMP_ROOT/runtime/backend.log" 2>/dev/null | cut -c1-10)"
fi

run_snippet "$DEV_COMMON"$'\n  dev_start --no-frontend'
expect_code "后端已在运行时重复启动不报错" 0 "后端已在运行"
expect_file_equals "重复启动没有换进程" "$TMP_ROOT/runtime/backend.pid" "$BACKEND_PID"

: > "$TMP_ROOT/npm-calls"
run_snippet "$DEV_COMMON"$'\n  dev_start --no-frontend --with-vision'
expect_code "dev start --with-vision 起两个流水线 dev server" 0
expect_file_equals "流水线 dev server 的端口与代理目标" "$TMP_ROOT/npm-calls" \
  "$(printf 'npm run dev @ vision PORT=%s PROXY_TARGET=http://localhost:%s\nnpm run dev @ visionPlus PORT=%s PROXY_TARGET=http://localhost:%s' "$VISION_DEV_PORT" "$DEV_BACKEND_PORT" "$VISION_PLUS_DEV_PORT" "$DEV_BACKEND_PORT")"
VISION_PID=$(cat "$TMP_ROOT/vision.pid" 2>/dev/null)
VISION_PLUS_PID=$(cat "$TMP_ROOT/visionPlus.pid" 2>/dev/null)
if [ -n "$VISION_PID" ] && [ -n "$VISION_PLUS_PID" ] \
  && kill -0 "$VISION_PID" 2>/dev/null && kill -0 "$VISION_PLUS_PID" 2>/dev/null; then
  ok "两个流水线 dev server 进程在后台运行"
else
  bad "两个流水线 dev server 进程在后台运行" "pid：${VISION_PID:-空} / ${VISION_PLUS_PID:-空}"
fi

run_snippet "$DEV_COMMON"$'\n  dev_stop'
expect_code "dev stop 停止所有后台进程" 0
if [ ! -f "$TMP_ROOT/runtime/backend.pid" ] && [ ! -f "$TMP_ROOT/runtime/vision.pid" ] && [ ! -f "$TMP_ROOT/runtime/visionPlus.pid" ] \
  && ! kill -0 "$BACKEND_PID" 2>/dev/null && ! kill -0 "$VISION_PID" 2>/dev/null && ! kill -0 "$VISION_PLUS_PID" 2>/dev/null; then
  ok "dev stop 之后 pid 文件与进程都没了"
else
  bad "dev stop 之后 pid 文件与进程都没了" "残留：backend=$BACKEND_PID vision=${VISION_PID:-空} visionPlus=${VISION_PLUS_PID:-空}"
fi

# --- setupProxy ---
# 用假的 http-proxy-middleware 顶替真模块，收集 createProxyMiddleware 的 target。
# PROXY_FILE 指定被测文件，PROXY_COUNT 是其中 createProxyMiddleware 的调用次数。
check_setup_proxy() {
  PROXY_TARGET="$1" PROXY_FILE="$2" PROXY_COUNT="$3" node -e '
    const path = require("path");
    const frontend = path.join(process.env.ROOT, "myapp/frontend");
    const hpm = require.resolve("http-proxy-middleware", { paths: [path.dirname(process.env.PROXY_FILE)] });
    require.cache[hpm] = {
      id: hpm,
      filename: hpm,
      loaded: true,
      exports: { createProxyMiddleware: (opts) => ({ __opts: opts }) },
    };
    const setup = require(process.env.PROXY_FILE);
    const uses = [];
    setup({ use: (...args) => uses.push(args) });
    const targets = uses
      .filter((args) => args.length === 2 && args[1] && args[1].__opts)
      .map((args) => args[1].__opts.target);
    const want = process.env.PROXY_TARGET || "http://localhost";
    const count = Number(process.env.PROXY_COUNT);
    if (targets.length !== count || targets.some((t) => t !== want)) {
      console.error("期望 " + count + " 处 target 都是 " + want + "，实际 " + JSON.stringify(targets));
      process.exit(1);
    }
    if (process.env.PROXY_FILE.endsWith("frontend/src/setupProxy.js")) {
      const chat = uses.find((args) => args[0] === "/frontend/distChat");
      if (!chat || typeof chat[1] !== "function") {
        console.error("没有挂载 /frontend/distChat 静态中间件");
        process.exit(1);
      }
    }
  ' >/dev/null 2>&1
}

for pair in "frontend:2" "vision:1" "visionPlus:1"; do
  name=${pair%%:*}
  count=${pair##*:}
  file="$ROOT/myapp/$name/src/setupProxy.js"
  if [ ! -d "$ROOT/myapp/$name/node_modules/http-proxy-middleware" ]; then
    skip "$name setupProxy 读取 PROXY_TARGET" "缺少 myapp/$name/node_modules"
    continue
  fi
  if check_setup_proxy "http://localhost:8080" "$file" "$count"; then
    ok "$name setupProxy 使用 PROXY_TARGET"
  else
    bad "$name setupProxy 使用 PROXY_TARGET" "PROXY_TARGET=http://localhost:8080 时 target 不是它"
  fi
  if check_setup_proxy "" "$file" "$count"; then
    ok "$name setupProxy 未设 PROXY_TARGET 时默认 localhost"
  else
    bad "$name setupProxy 未设 PROXY_TARGET 时默认 localhost" "默认 target 不是 http://localhost"
  fi
done

# --- dev 代理 /logout ---
# 前端「退出登录」跳 //<host>/logout：dev server 必须把 /logout 转发给后端，
# 否则只导航到 SPA、后端会话不清（退出登录静默失效）。
if [ ! -d "$ROOT/myapp/frontend/node_modules/http-proxy-middleware" ]; then
  skip "frontend setupProxy 代理 /logout" "缺少 myapp/frontend/node_modules"
else
  if node -e '
    const path = require("path");
    const file = path.join(process.env.ROOT, "myapp/frontend/src/setupProxy.js");
    const hpm = require.resolve("http-proxy-middleware", { paths: [path.dirname(file)] });
    require.cache[hpm] = {
      id: hpm,
      filename: hpm,
      loaded: true,
      exports: { createProxyMiddleware: (opts) => ({ __opts: opts }) },
    };
    const uses = [];
    require(file)({ use: (...args) => uses.push(args) });
    const proxied = uses
      .filter((args) => args.length === 2 && args[1] && args[1].__opts && Array.isArray(args[0]))
      .flatMap((args) => args[0]);
    if (!proxied.includes("/logout")) {
      console.error("代理路径缺少 /logout: " + JSON.stringify(proxied));
      process.exit(1);
    }
  ' >/dev/null 2>&1; then
    ok "frontend setupProxy 代理 /logout"
  else
    bad "frontend setupProxy 代理 /logout" "代理路径里没有 /logout"
  fi
fi

# --- po→mo 编译（G5-3）---
# pybabel 缺失/空 po/无 po 变更时跳过不失败；po 变更时执行 compile；compile 失败时报错。
mkdir -p "$TMP_ROOT/tr-repo/myapp/translations/zh/LC_MESSAGES"

run_snippet '
  ROOT_DIR="$TMP_ROOT/tr-repo"
  VENV_DIR="$TMP_ROOT/no-pybabel-venv"
  compile_translations
'
expect_code "pybabel 缺失时跳过 po→mo 编译不失败" 0 "跳过 po→mo 编译"

: > "$TMP_ROOT/tr-repo/myapp/translations/zh/LC_MESSAGES/messages.po"   # 空 po 骨架
mkdir -p "$TMP_ROOT/tr-venv/bin"
: > "$TMP_ROOT/pybabel-calls"
cat > "$TMP_ROOT/tr-venv/bin/pybabel" <<'EOF'
#!/bin/sh
printf '%s\n' "$*" >> "$TMP_ROOT/pybabel-calls"
exit 0
EOF
chmod +x "$TMP_ROOT/tr-venv/bin/pybabel"
run_snippet '
  ROOT_DIR="$TMP_ROOT/tr-repo"
  VENV_DIR="$TMP_ROOT/tr-venv"
  compile_translations
'
expect_code "空 po 骨架时跳过 po→mo 编译" 0 "跳过 po→mo 编译"
expect_file_equals "空 po 骨架时不调用 pybabel" "$TMP_ROOT/pybabel-calls" ""

# 有实际翻译内容的 po，且 .mo 比 .po 新 → 跳过
printf 'msgid "x"\nmsgstr "y"\n' > "$TMP_ROOT/tr-repo/myapp/translations/zh/LC_MESSAGES/messages.po"
touch "$TMP_ROOT/tr-repo/myapp/translations/zh/LC_MESSAGES/messages.mo"
sleep 1
run_snippet '
  ROOT_DIR="$TMP_ROOT/tr-repo"
  VENV_DIR="$TMP_ROOT/tr-venv"
  compile_translations
'
expect_code "po 无变更时跳过 po→mo 编译" 0 "无变更"
expect_file_equals "po 无变更时不调用 pybabel" "$TMP_ROOT/pybabel-calls" ""

# po 比 mo 新时触发编译
printf 'msgid "x"\nmsgstr "y\n"z"\n' > "$TMP_ROOT/tr-repo/myapp/translations/zh/LC_MESSAGES/messages.po"   # 改写使其比 mo 新
sleep 1
run_snippet '
  ROOT_DIR="$TMP_ROOT/tr-repo"
  VENV_DIR="$TMP_ROOT/tr-venv"
  compile_translations
'
expect_code "po 变更时执行 po→mo 编译" 0 "编译翻译"
expect_file_equals "po 变更时调用 pybabel compile -d myapp/translations" "$TMP_ROOT/pybabel-calls" "compile -d myapp/translations"

# pybabel compile 失败时报错退出，不静默当成功
: > "$TMP_ROOT/tr-repo/myapp/translations/zh/LC_MESSAGES/messages.po"
printf 'msgid "x"\nmsgstr "y"\n' > "$TMP_ROOT/tr-repo/myapp/translations/zh/LC_MESSAGES/messages.po"
sleep 1
cat > "$TMP_ROOT/tr-venv/bin/pybabel" <<'EOF'
#!/bin/sh
exit 3
EOF
chmod +x "$TMP_ROOT/tr-venv/bin/pybabel"
run_snippet '
  ROOT_DIR="$TMP_ROOT/tr-repo"
  VENV_DIR="$TMP_ROOT/tr-venv"
  compile_translations
'
expect_code "pybabel compile 失败时报错" 1 "pybabel compile 失败"

# ---- example build（示例库镜像族构建）----

run_snippet 'example_group_valid notebook && example_group_valid serving && example_group_valid nni && example_group_valid theia && example_group_valid pipeline'
expect_code "example_group_valid 五个合法族名" 0

run_snippet 'example_group_valid foo || echo "code=$?"'
expect_code "example_group_valid 非法族名返回 1" 0 "code=1"

run_snippet 'IMAGE_REGISTRY= example_registry_mode'
expect_code "example_registry_mode 未设 IMAGE_REGISTRY 用上游名且不推" 0 "hub=ccr.ccs.tencentyun.com/cube-studio push=0"

run_snippet 'IMAGE_REGISTRY=example.com/cube-studio example_registry_mode'
expect_code "example_registry_mode 设 IMAGE_REGISTRY 推该仓库" 0 "hub=example.com/cube-studio push=1"

run_snippet 'example_groups_expand'
expect_code "example_groups_expand 无参展开全部五族" 0 "notebook serving nni theia pipeline"

run_snippet 'set -- nni theia; example_groups_expand'
expect_code "example_groups_expand 传参原样返回子集" 0 "nni theia"

run_snippet 'example_groups_expand nni bad-group'
expect_code "example_groups_expand 非法族名报错退出" 1 "可用族"

run_snippet 'example_images nni'
expect_code "example_images 打印 nni 族镜像" 0 "nni:20250601"

run_snippet 'example_images pipeline'
expect_code "example_images 打印 pipeline 族镜像" 0 "colossalai"

run_snippet 'main'
expect_code "用法里出现 example build" 1 "example build"

printf '%d passed, %d failed, %d skipped\n' "$PASS" "$FAIL" "$SKIP"
[ "$FAIL" -eq 0 ]
