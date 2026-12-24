# run.sh 设计：本地开发（宿主机）+ 生产镜像打包/推送

> 日期：2026-12-15。状态：已获用户批准。dev 部分按用户 2026-12-15 的指示改为宿主机本地开发。

## 意图

一个入口脚本，两套能力：

- **dev**：本地开发。后端、前端都在宿主机跑；数据库和 Redis 用已经安装好的；run.sh 只提供环境安装与数据初始化。
- **prod**：服务器部署。构建并推送前后端镜像（容器）；部署仍在 k8s，脚本不操作集群。

## 目标

- `./run.sh dev install | build | start | stop | logs | status`
- `./run.sh prod build [--skip-frontend-build]`、`./run.sh prod push`
- 任何一步失败都报错退出，不静默兜底。

## 非目标

- dev 不使用容器和 docker compose。
- 不操作 k8s（push 后只打印该改什么）；不做多架构构建；不替用户登录镜像仓库。
- 不把 `.env.local` 的值打印到终端。

## 约束（已验证）

- 后端代码把容器路径写死：`/data/k8s/kubeflow/{pipeline/workspace,dataset,global}`（`project.py:162`、`config.py:708-720`、sqllab）、`/home/myapp/myapp`（`cli.py:940`）、`/home/myapp/kubeconfig/dev-kubeconfig`（`config.py:842`）；`myapp/static` 下四个符号链接指向容器路径。
- `myapp/run.py` 写死 80 端口。
- 本机：80 被 traefik 占用；`python3.11` 是 uv 管理的 3.11.13；`/data/k8s/kubeflow` 只有 `pipeline/workspace`（root 属主）；`/cube-studio`、`/home/myapp` 不存在。
- `install/docker/requirements.txt` 64 行全是 `name==version`；`sasl` 等需要编译。
- `myapp/frontend` 的构建会清空产物目录，连带删掉已入库的 `distChat/`。
- vision 构建 5 次里失败过 1 次：退出码 0、产物目录只有 `public/`、报 `[eslint] Error while loading rule 'react/display-name': absoluteStart is not defined`。未复现，根因未确定。
- Flask 没有 `/frontend/...` 路由；`distChat` 是预构建静态资产，资源引用是 `/frontend/distChat/...`。
- 后端镜像基于远程 base 镜像 `…:base-python3.9-20260501`，构建需联网；k8s 用 configmap 覆盖镜像里的 `config.py` / `project.py` / `entrypoint.sh`。

## 决定

### dev（宿主机）

```
./run.sh dev install                      # Python 3.11 venv、装依赖、核对、宿主路径预检、数据初始化
./run.sh dev build                        # 装三个前端依赖，构建 vision / visionPlus 静态产物
./run.sh dev start [--no-frontend] [--with-vision]
./run.sh dev stop | logs [backend|vision|visionPlus] | status
```

- **`dev install`**：`uv venv --python 3.11 .venv` → `uv pip install -r install/docker/requirements.txt` → 与 requirements 逐条核对 → 宿主路径预检 → 读 `.env.local` → `create_db.py`、`myapp db upgrade`、`myapp fab create-admin`、`myapp init`（建库、20 个迁移、admin、13 份种子），数据写进 `.env.local` 指向的已有库。
- **宿主路径**：后端写死的路径要与容器一致。`dev install` 发现缺项时用 sudo 一次性补齐（已就绪则不再 sudo；sudo 需要交互输入密码），随后 `verify_host_paths` 复核：
  ```
  sudo mkdir -p /home/myapp /cube-studio /data/k8s/kubeflow/{pipeline/workspace,dataset,global}
  sudo ln -sfn "$PWD" /home/myapp/myapp
  sudo ln -sfn "$PWD/install/docker/kubeconfig" /home/myapp/kubeconfig
  sudo ln -sfn "$PWD/aihub" /cube-studio/aihub
  sudo chown -R "$USER" /data/k8s/kubeflow
  ```
- **环境**：读根目录 `.env.local` 并 export；`MYSQL_URL` / `MYSQL_USER` / `MYSQL_PASSWD` 转成 `MYSQL_SERVICE`（口令做 URL 编码，库名默认 `kubeflow`，可用 `MYSQL_DB` 覆盖），`REDIS_URL` 转成 `REDIS_HOST` / `REDIS_PORT` / `REDIS_PASSWORD`，`ENVIRONMENT` 默认 `DEV`。缺文件或缺键直接报错。
- **`dev build`**：`myapp/frontend`、`myapp/vision` 用 `npm install`，`myapp/visionPlus` 用 `yarn install --frozen-lockfile`；构建 vision / visionPlus 并校验产物。
- **`dev start`**：后端用 `flask run --debug --with-threads --port $BACKEND_PORT`（默认 8080，热重载），独立会话后台运行，pid 和日志在 `/tmp/cubestudio-dev/`，等 `/health` 就绪；前端 dev server 在前台跑在 3000，`PROXY_TARGET` 指向后端；`--with-vision` 在 3001 / 3002 起 vision / visionPlus；`--no-frontend` 只起后端。`dev stop` 按进程组整组停止。
- **代理**：三个 `setupProxy.js` 的 target 读 `process.env.PROXY_TARGET`；主前端额外挂 `/frontend/distChat` 静态中间件，让智能对话前端在 dev 下可访问。
- **kubeconfig**：`dev-kubeconfig` 为空时警告需要 k8s 的功能不可用。

### prod（容器）

- 变量：`IMAGE_REGISTRY`（push 必须显式设置，没设就报错，不默认推上游；build 没设时用上游名字，只在本地）；`IMAGE_TAG`（默认 `git describe --tags --always`）。
- `prod build` 顺序：预检 → 备份 `distChat`（失败也恢复）→ 构建三个前端（`npm ci` / `yarn install --frozen-lockfile`）→ 恢复 `distChat` → 校验三个产物目录 → 构建后端镜像并按 requirements 逐条核对 → 构建前端 nginx 镜像（中间 tag `…:$IMAGE_TAG-base`）→ 品牌化 → 起临时容器自检。`--skip-frontend-build` 跳过前端构建并打印警告，产物校验仍执行。
- `prod push`：确认本地有同名镜像后推送；打印 `install/kubernetes/cube/overlays/kustomization.yml` 的 `newName` / `newTag` 该填什么。

### 改动的现有文件

1. `myapp/frontend/src/setupProxy.js`：两处 target 读 `PROXY_TARGET`；新增 `/frontend/distChat` 静态中间件。
2. `myapp/vision/src/setupProxy.js`、`myapp/visionPlus/src/setupProxy.js`：target 读 `PROXY_TARGET`。
3. `dev/common/Dockerfile`：`FROM` 改成 `ARG BASE_IMAGE`，默认值保持原镜像。
4. `.gitignore`：加 `/.env.local`、`/.venv/`。
5. 新增根目录 `MEMORY.md`（项目规约要求没有就新建）。

## 已知限制

- 真实镜像构建、品牌化、`prod push` 尚未执行过（权限阻塞）。
- 宿主路径准备需要 root；`dev install` 会调用 sudo，没有终端时这一步会失败。
- 前端构建失败时，`myapp/static/appbuilder` 下入库的 bundle 会被删掉，成功构建会重新生成。
- vision 构建偶发失败（见约束），所以强制校验产物。

## 修订记录

- 2026-12-15：dev 从 docker compose 改为宿主机本地开发；Python 用 3.11；数据库和 Redis 用已安装的，连接信息取 `.env.local`；数据初始化独立为 `dev install`。依据：用户指示「dev是本地开发，只有docker才是服务器要容器」「数据库和redis使用已经安装好的，不要自己建，你只需要提供数据的初始化,即在run.sh dev install」「环境配置取.env.local」「升级到使用Python 3.11」。
- 2026-12-15：`IMAGE_TAG` 默认值去掉 `--dirty`。前端重建会改动强制入库的 bundle，干净工作区里 build 打的是 `X`，构建完工作区变脏，push 算出 `X-dirty`，找不到刚构建的镜像。代价：tag 不再标记构建时工作区有改动。
- 2026-12-15：原设计要加 `/myapp/vision/node_modules` 到 `.gitignore`，前提不成立——`myapp/vision/.gitignore` 已经忽略它。
