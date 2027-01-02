# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 仓库性质

cube-studio（data-infra 上游的私有 fork，不再同步 tencentmusic 旧仓库）——云原生一站式 AI/MLOps/大模型平台：Flask-AppBuilder 单体后端 + 三个 React 前端 + Kubernetes 算力调度 + 算子模板（job-template）体系。

当前工作模式：**目标功能需求 + 分阶段补齐商业版缺口**。`docs/功能需求/` 是产品目标功能需求文档（`00-目标能力总览.md` 演示主线 + 域需求分册 `01`–`12` + `13-非功能性需求与选型偏好.md` 非功能约束与选型偏好），描述目标态功能与产品目标演示方向；历史核查与裁决过程记录在 git 历史与 `docs/superpowers/` 中可溯；`docs/superpowers/specs|plans/` 是各阶段设计与计划。补齐路线图：Phase 1 数据集/ML-DL 算子/chat 修复（进行中）→ Phase 2 推理服务 → Phase 3 大模型域 → Phase 4 AIHub → Phase 5 基础能力（详见 `docs/superpowers/specs/2026-12-15-catch-up-phase1-design.md` §4）。上游裁剪掉的功能优先从 git history 恢复，history 全史无源的才自研；裁决"不处理"的项不要重新翻案（见 `__issue.md` 与 git 历史）。

2027-01-01 起（用户指令）：**仓库外与商业版功能全部补齐**（设计 `docs/superpowers/specs/2027-01-01-commercial-external-design.md`）——多租户（`utils/tenant.py` + `ENABLE_MULTI_TENANT`）、计量计费（OpenCost 计量 + Lago 发票/钱包镜像 + 官方支付 SDK + `utils/billing/quota_scenes.py` 6 场景配额）、租赁（`utils/rental/`、`rental_instance`、`storage_lease`）、AIHub（`aihub/src/cubestudio` SDK + 运行时 + 一键转 + `automl` FLAML）、出血缘/大屏/模型定义/监控（OpenLineage+Marquez、Superset、React Flow+ONNX、Prometheus 严格客户端）、推理服务 JWT/分流/HPA/TensorBoard/镜像保存、Agent 配置（`chat_plugin` + `chat_agent`）、IM 机器人（钉钉/企业微信/微信）、8 国语言、ETL 内置引擎（`data_analysis` 47 算子 / `etl`）、镜像族与全部商业版悬空算子目录。**大模型网关（`/llm/api`、Token 中转）按用户裁决不实现**；**所有功能优先分析并集成成熟开源软件，避免重复造轮子**（选型表见设计 §7）。迁移 head：`f3e2d1c0b9a8`。

## 常用命令

统一入口 `run.sh`（完整设计见 `docs/superpowers/specs/2026-12-15-run-sh-design.md`）：

```bash
./run.sh dev install    # 建 uv venv(Python 3.11)、装依赖、准备宿主机路径、建库+迁移+admin+种子
./run.sh dev build      # 三个前端装依赖，构建 vision/visionPlus 静态产物到 myapp/static/appbuilder/
./run.sh dev start      # 后台起后端(flask 8080 热重载)，前台起前端 dev server(:3000)；--with-vision 额外起 :3001/:3002
./run.sh dev stop | logs [backend|vision|visionPlus] | status

./run.sh prod build [--skip-frontend-build]   # 构建三镜像：backend、frontend-nginx、品牌化 frontend（docker build --network=host）
IMAGE_REGISTRY=harbor.example.com/cube-studio ./run.sh prod push   # 推镜像；部署在 k8s（脚本不操作集群）
```

**测试**（unittest 风格，`test_*.py`）：

```bash
# 后端单测（按被测域分目录；chat_prompt 等需要环境变量时先 source .env.local）
.venv/bin/python myapp/tests/utils/test_dataset_files.py       # utils/ 域：dataset_files、sqllab、max_task_gpu
.venv/bin/python myapp/tests/views/test_home_menu.py           # views/ 域：home、pipeline_priority、service_pipeline_template
.venv/bin/python myapp/tests/tasks/test_beat_schedule.py       # tasks/ 域
.venv/bin/python myapp/tests/core/test_chat_media.py           # core/ 域
.venv/bin/python myapp/tests/admin/test_create_db.py           # admin/ 域：create_db、init_job_template_seeds
.venv/bin/python myapp/tests/migrations/test_migration_b7c4e1a9d2f3.py  # migrations/ 域：alembic 迁移测试

# 算子单测（在 job-template 目录下，PYTHONPATH 指向算子目录）
cd job-template && PYTHONPATH=job/data-process ../.venv/bin/python -m unittest discover -s job/data-process/tests

# 集成检查（需要 .env.local 里的数据库/Redis）
bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/phase1_dataset_check.py'

# run.sh 自身的行为测试（纯函数级，不碰 docker）
bash tests/run_sh_test.sh
```

迁移说明（2026-12-16）：`myapp/test_*.py` 已按被测域迁移到 `myapp/tests/{views,utils,tasks,core,admin,migrations}/`；根级 `tests/` 保留集成检查脚本（phase1_env + phase1_*/shelved_*），单元测试经 `sys.path` 注入根级 `tests/` 取 `phase1_env`。

# 主前端 jest 测试
cd myapp/frontend && npm test
```

数据库迁移（alembic/flask-migrate）：`PATH=.venv/bin:$PATH python myapp/bin/myapp db upgrade`；交互式查库走 usql skill（全局规则），应用自身的 schema 变更只走 alembic 迁移 + `myapp init` 种子，不要手改线上表。

## 架构

### 后端：Flask-AppBuilder (FAB) 单体（`myapp/`）

- 注册链路：`myapp/__init__.py` 创建 `app`/`appbuilder`/`db` → `myapp/views/__init__.py` **import 全部 view 模块**触发 FAB 注册（新增 view 必须加进这个文件，漏了页面/接口就整组消失）。
- 每个功能域一对文件：`views/view_<域>.py`（FAB ModelView + ModelRestApi，继承 `baseApi.py`/`baseSQLA.py` 基类）+ `models/model_<域>.py`（SQLA 模型）。菜单在 `views/home.py`（`disable: true` 是上游"置灰但路由仍注册"的设计，直达 URL 渲染损坏是既有裁决，不处理）。
- `config.py`（850 行）承载全部配置；运行时靠环境变量 `MYSQL_SERVICE`/`REDIS_HOST`/`ENVIRONMENT` 等注入（dev 下 run.sh 从 `.env.local` 推导）。多 k8s 集群在 `CLUSTERS` 配置，dev 集群 kubeconfig 放 `install/docker/kubeconfig/dev-kubeconfig`。
- 种子数据：`myapp/init/*.json`（job_template/chat/aihub/service…），`flask init`（`myapp/cli.py`）装载。语义 **add-only**：已有行不随 JSON 变化，显式更新必须用条目级 `force_update: true`。
- 异步任务在 `myapp/tasks/`（celery，broker/result 都是 Redis）；通用工具在 `myapp/utils/`（cache、`sqllab/` 查询执行、`dataset_files.py` 上传/探索）。
- SQLA 版本敏感：**SQLAlchemy 必须 1.4.x**（flask_sqlalchemy 2.5.1 在 2.x 直接崩）；`uv pip install` 未加约束会把 1.4.49 升到 2.x，装包后核对 `sqlalchemy.__version__`，或 `--constraint install/docker/requirements.txt`。

### 前端：三个独立项目，产物入库（`myapp/frontend` / `myapp/vision` / `myapp/visionPlus`）

- `frontend`：主控制台。React 17 + TypeScript + antd 4 + mobx，CRA 式 `scripts/*.js` 构建（npm）；页面在 `src/pages/`，路由注册在 `src/routerConfig.tsx`（新页面要同时加路由与 `home.py` 菜单）；dev 代理 `src/setupProxy.js` 读 `PROXY_TARGET`。
- `vision`（AI pipeline 流程图）/ `visionPlus`（数据 ETL pipeline）：独立构建，产物分别写入 `myapp/static/appbuilder/vison/`、`visonPlus/`（注意 `vison` 是历史拼写），流水线页面才可用。visionPlus 用 **yarn**（`--frozen-lockfile`，否则 lock 被重写），frontend/vision 用 npm。
- **构建产物入库机制**：`myapp/static/appbuilder/` 被 .gitignore 忽略，但带内容 hash 的 bundle 与 `frontend/distChat/`（预构建智能对话资产，无源码）**强制入库**（`git add -f`）。`frontend` 的构建会清空产物目录连带 distChat，run.sh `prod build` 负责 distChat 备份/恢复。重建 bundle 后 git 会显示旧文件删除——发布前确认后重新 `git add -f`。

### 算子模板（`job-template/job/<name>/`）

每个算子一个目录：`src/`（代码）+ `Dockerfile` + `build.sh`（镜像构建）+ 模板注册参数规范（见 `job-template/README.md`）。平台运行链路：算子镜像 → 页面/种子 JSON 注册为 `job_template` 表行（启动参数是 JSON schema）→ pipeline 编排 → k8s 调度。新算子的种子走 `myapp/init/init-job-template.json`（需 force_update 才能更新存量行）。

### 部署

- k8s（`install/kubernetes/cube/overlays`，kustomize）：**configmap `kubeflow-dashboard-config` 覆盖镜像里的 `config.py`/`project.py`/`entrypoint.sh`**——改这三个文件只改镜像不生效，必须同步 `overlays/config/`；只换镜像 tag 也不会带上这些文件改动。同步走 `python install/kubernetes/cube/overlays/sync_config.py`（config.py 只保留两块 `overlay-only` 标记块为运维编辑区，其余取镜像源），`myapp/tests/admin/test_k8s_overlay_sync.py` 守卫漂移。
- docker-compose 本地调试（`install/docker/`，历史方式，现在 dev 主走 run.sh 宿主机模式）。
- 后端把容器路径写死：`/data/k8s/kubeflow`、`/home/myapp/myapp`、`/cube-studio/aihub`——宿主机 dev 靠符号链接对齐（`run.sh dev install` 自动准备，需一次 sudo）。

## 项目级约定与坑

根目录 `MEMORY.md` 记录已验证的环境事实与踩坑（**持续维护，是首要参考**），当前要点：

- **dev 本地、prod 容器**：dev 后端/前端全在宿主机跑（flask :8080，80 端口被 traefik 占用且 run.py 写死 80）；数据库/Redis 用已安装的实例，连接信息取根目录 `.env.local`（含密钥，已 gitignore，**不要打印其值**）。
- 本机只有 `docker compose` 没有 `docker-compose`；`python3.11` 是 uv 管理的（venv 专用），系统 python3 是 3.14 装不了需编译的包；node 24 可构建三个前端（README 建议 node 16 已过时）。
- 后端 base 镜像依赖在远程仓库（构建需联网）；`prod build` 会逐条核对镜像内依赖与 `install/docker/requirements.txt`，不一致会给出重建 base 镜像的命令。
- vision 构建偶发失败（eslint `react/display-name` 报错，退出码 0 但无产物）——run.sh 已强制校验三个产物目录的 `index.html` 与主 bundle；遇到构建失败先查产物目录是否为空。
- `db.session` 读并发坑：独立 session（celery 等）提交后，已开启快照事务的 `db.session` 会读到旧值，先 `db.session.rollback()` 再读。
- Redis 服务器侧故障（MISCONF 等）是系统错误：应用侧快速失败是正确行为，禁止加"缓存失败就跳过"的兜底（业务降级才允许 fallback，两者严格区分）。
- zsh 下等号开头的参数（如 `echo ====`）要加引号。
- 模块化铁律：单代码文件 ≤1000 行；`myapp/views/view_*.py` 与 `models/model_job.py` 等已接近上限，新增功能优先拆 mixin/utils 模块（参考 `chat_media_mixin.py`、`utils/sqllab/query_exec.py` 的拆法）。

## 工作流程约定

- 功能补齐走 superpowers 流程：设计（`docs/superpowers/specs/`）→ 计划（`docs/superpowers/plans/`）→ TDD 实现；测试先行（unittest），假成功/静默降级/吞异常零容忍（sqllab "不执行却标 success" 就是本仓库要消除的典型缺陷）。
- commit 消息中文 Conventional Commits（`feat:`/`fix:`/`docs:`），裁决类改动先记档再改码（大量 `docs:` commit 是裁决证据链，git log 可作功能恢复的考古来源）。
- 工作树常有跨会话未提交的 WIP：**不触碰、不提交、不把 WIP 编进前端 bundle**（bundle 重建要等 WIP 落库后）。
- 用户未明确要求时不要 commit/push；改动停留在工作树由用户验收。
