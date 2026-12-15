# cube-studio 工作区记忆

> 只记录已验证的环境事实与踩坑。

## 开发与部署的边界

- dev 是本地开发：后端、前端都在宿主机跑，不用容器。docker（prod）才是服务器部署。
- dev 的数据库和 Redis 用已经安装好的，run.sh 不自己建；环境配置取根目录 `.env.local`（含密钥，已进 `.gitignore`，不要打印它的值）。
- 后端代码把容器路径写死了（`/data/k8s/kubeflow`、`/home/myapp/myapp`、`/cube-studio/aihub`），宿主机上要建符号链接对齐；`./run.sh dev install` 会检查并打印命令。
- dev 的 Python 环境用 3.11（`uv venv --python 3.11 .venv`）；后端镜像的 base 仍是远程的 3.9 镜像。

## 本机环境

- 80 端口被 traefik 占用（root 进程）。`myapp/run.py` 写死 80 端口，所以 dev 用 `flask run --port 8080`。
- 只有 `docker compose`（v5.1.3），没有 `docker-compose` 命令。
- `python3.11` 是 uv 管理的 3.11.13；没有 python3.9；系统 python3 是 3.14（装不上 `sasl` 等要编译的包）。
- `/data/k8s/kubeflow` 只有 `pipeline/workspace`，且是 root 属主；`/cube-studio`、`/home/myapp` 不存在。
- 宿主机 node 24 / npm 10 / yarn 1.22；`install/docker/README.md` 建议 node 16，但三个前端在 node 24 上都能构建。

## 构建与打包

- 后端 base 镜像 `ccr.ccs.tencentyun.com/cube-studio/kubeflow-dashboard:base-python3.9-20260501` 在远程仓库，构建需联网；`install/docker/README.md` 的构建命令带 `--network=host`。
- `myapp/frontend` 的构建脚本会清空 `myapp/static/appbuilder/frontend`，连带删掉入库的 `distChat/`。`run.sh prod build` 负责备份和恢复。
- vision 构建偶发失败：退出码 0、产物目录只有 `public/`、报 `[eslint] Error while loading rule 'react/display-name': absoluteStart is not defined`。2026-12-15 试构建 5 次失败 1 次，未复现、根因未确定。`run.sh` 因此强制校验三个产物目录的 `index.html` 和主 bundle。
- `myapp/visionPlus` 用 `yarn install` 会重写 `yarn.lock`；用 `yarn install --frozen-lockfile` 不改写。
- `myapp/static/appbuilder/{frontend,vison,visonPlus}` 被 `.gitignore` 忽略，其中带内容 hash 的 bundle 是强制入库的；重建后 git 会显示旧文件被删除。

## 部署

- k8s 用 configmap `kubeflow-dashboard-config` 覆盖镜像里的 `config.py` / `project.py` / `entrypoint.sh`（`install/kubernetes/cube/overlays/config/`）。只换镜像 tag 不会带上这些文件的改动。

## 工具行为

- GateGuard 钩子会拦截会话首条 Bash 命令和对新路径的首次 Write/Edit；在消息里陈述事实后原样重试即可通过。
