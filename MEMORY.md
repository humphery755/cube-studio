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

## 外部依赖现状（2026-12-15）

- Redis（192.168.172.33:16379，`.env.local` 的 REDIS_URL）2026-12-15 起处于 MISCONF 状态：RDB 快照写盘失败 + `stop-writes-on-bgsave-error`，所有写命令（含 PING 经 redis-py 的包装）被拒。影响：`整体资源`页等用到 `cache.set` 的接口 500（读接口正常）。这是服务端磁盘/权限问题，需管理该机器的人修；应用侧快速失败是正确行为，不要加"缓存失败就跳过"的兜底。
- 15 个禁用菜单页（后端无 view 实现，`home.py` 菜单里标 `disable: true`，如算力租赁/TOKEN 租赁/计量计费/服务网关/Agent配置等）直达 URL 会渲染损坏（Cannot GET 文本/空白页）——上游既有设计（菜单置灰但路由仍注册），已裁决保持现状不处理。

## Phase 1 功能补齐（2026-12-16，无人值守会话产出，工作树未提交）

- **前端 bundle 待重建**：本会话新增了 DatasetUpload/DatasetExplore 两页面与路由，但工作树有上一会话未提交的 WIP，构建会把 WIP 编进产物；WIP 提交后执行 `./run.sh prod build`（或按 run.sh `build_frontends` 的 distChat 备份恢复流程）再 `git add -f` 入库。
- **种子 force_update 通道**：`myapp init` 现支持种子条目 `force_update: true` 显式更新既有模板行（默认仍 add-only）；当前置位的有 dataset、特征处理 23 条、机器学习 14 条、hyperparameter-search、sklearn、model-evaluation。
- **不减功能 ≠ 保冗余（2026-12-16 用户三轮澄清）**：判断对象是功能集合——规划占位（ray/nni 分布式超参搜索等未实现功能的键）保留或补实现，禁止因报错清理；同一功能的键名拼写变体（hyperparam-search-ray/-nni、kmean）是冗余，已从种子删除（161 键）。DB 既有行 `hyperparam-search`（无种子支撑的遗留变体）待用户点头后删。
- **sqllab 引擎占位补真执行**：impala 恢复注册并做成真执行（impyla 方言）；clickhouse-sqlalchemy 钉 0.2.4（0.3.x 仅支持 SQLAlchemy 2.0，本平台钉 1.4.49）；thrift 钉 0.16.0（impyla 硬钉，pyhive/thrift-sasl 兼容）。
- **两个算子镜像未构建/未推送**：`data-process:20261215`、`ml-process:20261215` 的 Dockerfile/build.sh 就位，但本机 docker build 拉基础镜像网络受限（挂起 2.5h 无进展已中止）；部署前需在有网环境构建并 push。镜像内钉版：sklearn 1.5.2 + lightgbm 4.5.0 + catboost 1.2.7（兼容组合）。
- **宿主机 venv 与镜像库版本有意偏差**：宿主 sklearn 1.9.1 需要 lightgbm≥4.6 / catboost≥1.2.9（旧版缺 `__sklearn_tags__`）；算子测试只覆盖跨版本稳定 API。
- **uv pip 装包会把 SQLAlchemy 从 1.4.49 升到 2.x**（flask_sqlalchemy 2.5.1 直接崩）：装包后必须核对 `sqlalchemy.__version__`，或用 `--constraint install/docker/requirements.txt`。
- **sqllab 引擎依赖**：venv 已装 presto-python-client（PyHive presto dialect 需要）与 clickhouse-sqlalchemy（`clickhouse+native` 方言）；requirements.txt 已同步。无这些包时 create_engine 报 NoSuchModuleError 属预期。
- **db.session 读并发提交的坑**：应用代码经独立 session（如 celery `session_scope(nullpool=True)`）提交后，`db.session` 若已开启快照事务（如读过对象属性）会读到旧值；测试/脚本需先 `db.session.rollback()` 再读。
- **Redis MISCONF 对 chat 的影响**：chat() 末尾的历史上下文 `cache.set` 仍是上游的 try/except print（吞错）——成功的对话在 Redis 故障时会得到无历史续聊而非报错；是否改为快速失败留待裁决（见会话最终报告）。
- **测试入口**：单测 `.venv/bin/python myapp/tests/<域>/test_*.py`（chat_prompt 需先 `source .env.local`；全域收集 `PYTHONPATH=. .venv/bin/python -m unittest discover -s myapp/tests/<域> -t myapp/tests/<域>`）；算子 `cd job-template && PYTHONPATH=job/<名字> ../.venv/bin/python -m unittest discover -s job/<名字>/tests`；三档集成 `bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/phase1_{dataset,sqllab,chat}_check.py'`。
- **run_sh_test 两个前提**：不要 source .env.local 跑（「缺 MYSQL_USER 时报错」用例要求环境无该变量）；宿主机正跑真实 dev server 时 dev 用例会撞 3001/3002——已用 free_port 隔离（run.sh 三端口 env 优先可覆盖）。

## ETL × Airflow 真实对接（2026-12-16，用户裁决 Airflow 路线，工作树未提交）

- **架构**：一个 ETL_Task = 一个 Airflow DAG（任务级 crontab/selfDepend 语义只能在 DAG 级承载）；DAG 结构由 Airflow 侧**工厂文件**拉取平台 `/etl_pipeline_modelview/api/airflow/configs` 生成（单向拉取，配置唯一真源在平台 DB，无文件同步基础设施）。设计/计划：`docs/superpowers/{specs,plans}/2026-12-16-etl-airflow-integration*`。
- **新文件**：`myapp/utils/etl_airflow_client.py`（REST 客户端，submit/delete/jump 真实化）、`install/airflow/{dag_spec.py,cube_studio_dag_factory.py,docker-compose.yaml,kubernetes.yaml,README.md}`；测试 4 个 19 用例全绿（client 12/engine 6/configs 2/factory 5）。
- **AIRFLOW_HOST 空时 ETL 提交按钮不渲染**（`view_etl_pipeline_airflow.py` run_button 判空）——无后端不提供假入口；配置后（dev 加 .env.local，run.sh load_env_file 全量透传零改动）按钮出现。
- **dolphinscheduler/azkaban 两引擎仍是空壳**（submit 返回假链接、delete pass）——用户裁决 Airflow 先行，两者维持现状不放大，落地验证后评估同模式补齐或裁撤。
- **工厂容错边界**：平台不可达时工厂产出空集不抛（Airflow 侧组件对外的业务降级，防平台宕机连坐 Airflow 解析）——与平台自身快速失败铁律分属两个组件，边界记在设计 §3.4。
- **未验证项**：Airflow 运行时交互（dagRun 真实触发/DAG 消失）需 `docker compose up -d` 起真集群走查（README 三步接入）；本机未起，契约层全部 mock 验证。
- `view_etl_pipeline_airflow.py` 984 行（贴 1000 上限），后续改它优先外置逻辑到 utils（本批 etl_airflow_client 即此模式）。

## ETL × Airflow 集成验收补完（2026-12-24，D8 终验）

- **standalone down/up 密码漂移**：`docker compose down && up -d` 重建会重新生成 `/opt/airflow/standalone_admin_password.txt`，`.env.local` 旧值立即 403（GET 也 403，易误判权限）——比对密码文件与 .env.local 是否一致再查别的。
- **sqlite 锁可静默打死 scheduler**：standalone 初始化期多进程争 sqlite 锁会把 scheduler 打死（`database is locked` → shutdown），webserver 仍 200 响应——**就绪判据必须查进程表有 `airflow scheduler`，不能只 curl webserver**。初始化完成后重启争用窗口小得多。
- **单测 discover 跑法**：`bash -c 'set -a; source .env.local; set +a; PYTHONPATH=. .venv/bin/python -m unittest discover -s myapp/tests/utils -t myapp/tests/utils'`——`-t` 指向目录本身（模块裸名，测试头部的 ensure_mysql_service 先于 myapp 包 init 执行）；从仓库根 `-t .` 会在 ensure 前 import myapp 包导致 URI 空崩。test_sqllab_kill.py 直跑静默 exit 0（已知现象）也必须走 discover。
- **DAG 工厂只调度 shell 算子**：`task-config.command` 是 Airflow 侧唯一执行体（BashOperator 直跑）；模板算子（cos导入hdfs/SQL/pyspark 等平台算子）无 command 不生成 DAG——假执行零容忍判据，勿"补全"。
- **Airflow 2.9.3 dagRuns POST 请求体禁带 None 值键**：`{'logical_date': None}` 报 400（NoneType 不能转 PyString）——省略键即用当前时刻。
- **ETL 提交=全任务 DAG 同一 logical_date 触发**（终审 #4 修复）：ExternalTaskSensor 默认等「同 logical_date 的外部 run」，只触发根则 schedule=None 的下游永不跑。手动提交与 crontab 调度并存时下游会被双触发（已记档的取舍）。
- **服务端渲染页动态值必须 html.escape**（runs_page 教训）：pipeline 名/任务名/dag_id 都是用户可控串，`%` 拼 HTML 即存储型 XSS；FAB API csrf_exempt + browser cookie 使其可带会话调任意接口。

## 全生命周期业务用例 web 测试（2026-12-24/25，AI+浏览器执行）

- **k3s 已纳管进平台 dev 集群**（用户授权）：`install/docker/kubeconfig/dev-kubeconfig` 已填 k3s.yaml（server 127.0.0.1:6443），`myapp/config.py` CLUSTERS.dev.HOST 改为 `127.0.0.1`（HOST 只用于拼接 web 入口 URL，不是集群连接地址）。集群管理页探活「可达 1/1 节点，CPU 12 核/内存 30GB/GPU 0 卡」。注意 `~/.kube/config` 的 token 是过期的（401），别用它。
- **测试报告**：`docs/测试用例/AI数据全生命周期-执行记录-2026-12-24.md`（44 用例逐条结论 + 失败明细 + 清理记录）。
- **测试发现 4 个问题已提 issue**（humphery755/cube-studio 已启用 issues）：#1 sqllab limit 校验大小写敏感（`'limit' in q.qsql`，大写 LIMIT 误拒）；#2 数据集登记容器内路径被 pre_add 静默剔除（`view_dataset.py:320` 硬编码 `/home/myapp/myapp/static/`，宿主机符号链接 `/home/myapp/myapp`→项目根 少一层 myapp，与上传侧 resolve_local_path 用 app.root_path 不一致）；#3 同名同版本数据集/模型重复登记未拒绝（DB 无 (name,version) 唯一约束，折叠进 children 隐藏）；#4 chat 流式接口 LLM 连接失败时前端无限「思考中」无错误反馈（后端直连 api.openai.com 网络不可达）。
- **ETL 任务流遗留测试数据已清理（2026-12-25）**：「Airflow 对接走查」pipeline 已删（无关联 ETL_Task、Airflow 容器内无 DAG，系孤立记录）；任务流页仅剩 dau计算 种子。
- **自建镜像统一走 tydic 仓库（2026-12-25 用户指示）**：`.env.local` 已加 `IMAGE_REGISTRY=registry.tydic.com/cube-studio`；**源镜像**（Dockerfile FROM 的地址）保持不动，**目标镜像**（本机构建产物）tag/push 用 tydic。tydic HTTPS 证书有效（无需 insecure 配置）、docker 登录态存在、平台已注册 tydic 仓库（hubsecret `registry-tydic-com`）；horovod 基础镜像由用户切到 `registry.tydic.com/horovod/horovod`。**已推 20 个**：data-process/datax/volcano/dataset/ml-process/vision-process/model_download/model_register/model_convert/deploy-service/hyperparameter-search-nni/paddle/model_offline_predict/mxnet/spark/tf_model_offline_predict/tf/pytorch/horovod/label-studio-import。构建修复 7 处上游 Dockerfile 失效（get-pip.py 按 Python 版本用专用 URL：datax 3.9/spark 3.8；datax 补装 python3.9-distutils；wget github 的 4 个 Dockerfile 加 ARG HTTP_PROXY 代理透传；model_convert 的 pip 加 --timeout 60 --retries 5 防断流挂死；tf_model_offline_predict 的 sklearn→scikit-learn；label-studio-import 以算子目录为构建上下文而非 job-template 根）。教训：**pip 下载断流无超时会无限挂起**（流量采样判断卡死有效）；**docker build 上下文=cwd**（目录漂移会 build 立即失败且 tail 管道看不到错误）；**各算子 build.sh 的构建上下文不统一**（多数以 job-template 根，label-studio-import 以自身目录）。k3s 是空集群（无平台 ns），集群侧 secret/平台组件未部署，运行侧另议。
- **sqllab 数据源机制**：数据库字段是用户手填的 SQLAlchemy URI（input-select），30 天内成功过的 URI 自动回填下拉；dev 无已注册数据源时默认显示无效占位文本 `mysql+pymysql`（提交即报 URL 解析错误，属预期显式报错）。
- **算子镜像缺口（本次实测）**：本机仅 `ray-va-base:latest`；datax/data-process/volcano/download/model-convert 等均未构建——k8s 已通但训练/推理/制备类用例仍环境阻断（+GPU 0 卡）。
- **sqllab 查询记录无删除接口**（前端「删除」只清本地状态，Sqllab_Query 表是审计数据）。
