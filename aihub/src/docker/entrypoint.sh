#!/usr/bin/env bash
# AIHub 应用容器入口：执行场景初始化脚本（可选 /init.sh）后运行传入命令（如 python app.py web）。
set -euo pipefail
export APPNAME="${APPNAME:-$(basename "$PWD")}"
if [ -f /init.sh ]; then
  # shellcheck disable=SC1091
  source /init.sh
fi
exec "$@"
