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
- 2026-12-31 宿主出现随机进程段错误：vision 构建中 node 主进程 / fork-ts-checker 子进程在 V8 内部随机地址 SIGSEGV（core 堆栈分别为 `MoveOptimizer::CompressGaps`、`String::WriteToFlat`、`ConcurrentMarkingVisitor`，node 22/24 均复现；react-app-rewired 的 bin 对非 SIGKILL/SIGTERM 信号直接 `process.exit(1)`，所以日志只停在 Browserslist 一行）。同时 chrome、firefox(libxul)、python、docker 等无关进程也有 segfault / general protection fault，内核日志有 `zswap: Decompression error from zswap (lzo)`；本机 2×16G 非 ECC DDR4，swap 用 9G+。排除仓库代码因素（重建产物与入库 hash 一致），需按内存/内核故障排查：memtest86+、换内存条、或换内核/关 zswap。重试 `./run.sh dev build` 可临时成功。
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

- **k3s 已纳管进平台 dev 集群**（用户授权；旧集群已销毁，2027-01-02 k3d 重建后的接入见文末）：`install/docker/kubeconfig/dev-kubeconfig` 已填 k3s.yaml（server 127.0.0.1:6443），`myapp/config.py` CLUSTERS.dev.HOST 改为 `127.0.0.1`（HOST 只用于拼接 web 入口 URL，不是集群连接地址）。集群管理页探活「可达 1/1 节点，CPU 12 核/内存 30GB/GPU 0 卡」。注意 `~/.kube/config` 的 token 是过期的（401），别用它。
- **测试报告**：`docs/测试用例/AI数据全生命周期-执行记录-2026-12-24.md`（44 用例逐条结论 + 失败明细 + 清理记录）。
- **测试发现 4 个问题已提 issue**（humphery755/cube-studio 已启用 issues）：#1 sqllab limit 校验大小写敏感（`'limit' in q.qsql`，大写 LIMIT 误拒）；#2 数据集登记容器内路径被 pre_add 静默剔除（`view_dataset.py:320` 硬编码 `/home/myapp/myapp/static/`，宿主机符号链接 `/home/myapp/myapp`→项目根 少一层 myapp，与上传侧 resolve_local_path 用 app.root_path 不一致）；#3 同名同版本数据集/模型重复登记未拒绝（DB 无 (name,version) 唯一约束，折叠进 children 隐藏）；#4 chat 流式接口 LLM 连接失败时前端无限「思考中」无错误反馈（后端直连 api.openai.com 网络不可达）。
- **ETL 任务流遗留测试数据已清理（2026-12-25）**：「Airflow 对接走查」pipeline 已删（无关联 ETL_Task、Airflow 容器内无 DAG，系孤立记录）；任务流页仅剩 dau计算 种子。
- **自建镜像统一走私有仓库（2026-12-25 用户指示）**：`.env.local` 已加 `IMAGE_REGISTRY=<私有仓库>/cube-studio`；**源镜像**（Dockerfile FROM 的地址）保持不动，**目标镜像**（本机构建产物）tag/push 用私有仓库。私有仓库 HTTPS 证书有效（无需 insecure 配置）、docker 登录态存在、平台已注册该仓库（hubsecret 与仓库对应）；horovod 基础镜像曾切到私有仓的 horovod 镜像。**已推 20 个**：data-process/datax/volcano/dataset/ml-process/vision-process/model_download/model_register/model_convert/deploy-service/hyperparameter-search-nni/paddle/model_offline_predict/mxnet/spark/tf_model_offline_predict/tf/pytorch/horovod/label-studio-import。构建修复 7 处上游 Dockerfile 失效（get-pip.py 按 Python 版本用专用 URL：datax 3.9/spark 3.8；datax 补装 python3.9-distutils；wget github 的 4 个 Dockerfile 加 ARG HTTP_PROXY 代理透传；model_convert 的 pip 加 --timeout 60 --retries 5 防断流挂死；tf_model_offline_predict 的 sklearn→scikit-learn；label-studio-import 以算子目录为构建上下文而非 job-template 根）。教训：**pip 下载断流无超时会无限挂起**（流量采样判断卡死有效）；**docker build 上下文=cwd**（目录漂移会 build 立即失败且 tail 管道看不到错误）；**各算子 build.sh 的构建上下文不统一**（多数以 job-template 根，label-studio-import 以自身目录）。k3s 运行侧已部署打通（见下节）。
- **源镜像 vs 用户自建镜像（勿混）**：源镜像地址 = 上游 `ccr.ccs.tencentyun.com/cube-studio/*`（Dockerfile FROM / 未自建模板种子 / `config.py` 的 NOTEBOOK_IMAGES·INFERNENCE_IMAGES 等）及公共 `python:3.9`、`ubuntu:*`、`nvidia/cuda:*`，保持原样；用户自建产物地址 = 私有仓库 `<IMAGE_REGISTRY>/*`（`build-images.sh` 22 个 + 新算子 build.sh 产物，tag 20261215/20261225/20261226）。2026-12-30 registry 实查：22 个自建镜像在仓（6 个 12-27 重建，nlp-process/paddleocr-vl 12-30 补建）；已纠正种子 `label-studio`→私有仓 label-studio-import:20261225、`model-offline-predict`→私有仓 model_offline_predict:20261225（gitpath 对齐实际目录）；`horovod`/`mxnet`/`paddlejob` 商业占位种子真实化（image_name 切私有仓镜像、horovod command 修 `python start.py`、按 README 补 `job_template_args`、force_update），并经 `myapp init` 刷入 dev DB。**paddleocr-vl 构建踩坑（2026-12-30）**：基础镜像 python:3.9 已是 Debian trixie（旧包名 `libgdk-pixbuf2.0-0` 失效→`libgdk-pixbuf-2.0-0`）；`paddlepaddle==2.6.1` 在 py3.9 无发行版→2.6.2；`cv2` 缺 `libGL.so.1` 需 apt 装 `libgl1`；容器内 pip 拉 aliyun 极慢（~100kB/s，curl 同域名却 12MB/s）→ index 切 tuna。**已解决（2026-12-30）**：镜像升级 `paddleocr[doc-parser]==3.8.0` + `paddlepaddle==3.2.1`（PaddleOCR-VL 要求 paddleocr>=3.8.0/paddlepaddle>=3.2.1），`start.py` 改 `PaddleOCRVL()` 无参构造 + `_to_markdown` 兼容 paddlex Result（dict 子类 `.markdown`→`markdown_texts`）；升级后 paddle→weasyprint import 顺序 SIGABRT 消失；已重建推送 20261226 并冒烟（import 与 PaddleOCRVL 实例化起下载模型均 OK）。**notebook `/notebook_modelview/api/_info` KeyError 'node_selector'**：根因是 `set_column` 在请求期动态改 `add_columns`（加 node_selector/resource_rdma），而 marshmallow schema 在启动时按类级列构建缺这两列 → `_get_fields_info` KeyError；已把 node_selector/resource_rdma 补进 `Notebook_ModelView_Base` 与 `Notebook_ModelView_SDK_Api` 的类级 add/edit/show 列并补单测。另 main 分支快进合并（98fb1f8，含 OAUTH_PROVIDERS 配置，修 test_llm_example_seeds 的 KeyError）后重跑 `myapp init` 刷库。
- **sqllab 数据源机制**：数据库字段是用户手填的 SQLAlchemy URI（input-select），30 天内成功过的 URI 自动回填下拉；dev 无已注册数据源时默认显示无效占位文本 `mysql+pymysql`（提交即报 URL 解析错误，属预期显式报错）。
- **算子镜像缺口（本次实测）**：本机仅 `ray-va-base:latest`；datax/data-process/volcano/download/model-convert 等均未构建——k8s 已通但训练/推理/制备类用例仍环境阻断（+GPU 0 卡）。
- **sqllab 查询记录无删除接口**（前端「删除」只清本地状态，Sqllab_Query 表是审计数据）。

## k3s 运行侧部署打通（2026-12-25）

- **集群组件**：argo 3.4.3（`install/kubernetes/argo/install-3.4.3-all.yaml`，镜像走 ccr.cube-argoproj 国内仓）部署于 kubeflow ns，workflow-controller 常驻 Running；`pipeline-runner` SA/ClusterRole（`argo/pipeline-runner-rolebinding.yaml`）；节点 label 需打 `kubeflow/cpu/train/org=public`（task 无 selector 时平台注入默认 `cpu=true;train=true;org=<项目组>`，label 缺失 pod 永久 Pending）。
- **4 平台 ns**（pipeline/jupyter/service/automl）：各建私有仓库拉取 secret（凭据取自 `~/.docker/config.json` 中该仓库的 auth）+ `kubeflow-user-workspace` PVC（task 默认挂载）。**local-path 只支持 RWO**，RWX 会 ProvisioningFailed 卡 Pending。
- **artifact 存储用 SeaweedFS 替代 minio**：minio 镜像全网拉不到（docker.io 匿名 token 401 限流、mirror 全 403/无 tag、官方 dl.min.io 已 410 归档、containerd 不认环境代理）；SeaweedFS 4.59 单二进制（GitHub 走代理下载），systemd 服务 `seaweedfs-s3`（二进制/iam 配置在 `/opt/seaweedfs`，数据 `/data/k8s/kubeflow/seaweed`，S3 :9000、volume :9080 避让 flask 8080），凭据复用 `my-minio-cred`（minio/minio123），bucket `mlpipeline`；argo configmap `artifactRepository` endpoint 已切 `192.168.117.8:9000`（节点 IP 写死）。minio deployment 已缩 0 副本（2027-01-02 起仓库已删除 minio 部署，统一对接外部 s3）。**configmap patch 单行值（如 `archiveLogs: false`）会让 controller fatal（yaml line 2 报错）——须传完整多行 s3 块或 `{}`**。
- **端到端验证 Succeeded**：平台 API 建 pipeline/task → run_pipeline → argo workflow → pod 调度 → 拉镜像（私有仓库拉取 secret 生效）→ 业务容器 exit 0 → artifact 归档 SeaweedFS → workflow Succeeded。验证数据已清理（pipeline/task DB 行清零、k8s 无残留）。
- **种子镜像已对齐私有仓**（2026-12-25）：init-job-template.json 61 个模板 image_name 切私有仓库地址（15 组映射、远端 manifest 逐一验证；种子 model-convert 连字符对齐远端下划线 model_convert），条目加 force_update 经 `flask init` 刷新存量。**修 7 条引用不存在分组的种子缺陷**（sparkjob「数据处理」→「数据处理工具」，6 个分布式模板「分布式框架」→「分布式加速」）——分组缺失时 create_template 静默跳过，7 模板此前从未入库。DB 终态 私有仓 61/ccr 70/公共 31。
- **`flask init` 运行方式**：需复刻 run.sh 推导——`MYSQL_URL` 是 JDBC 格式（`jdbc:mysql://host:port/db?...`），转成 `MYSQL_SERVICE=mysql+pymysql://user:pass@host:port/db?charset=utf8mb4` 再跑（urlencode 凭据）。
- **`run_pipeline` 吞异常已修**（`view_pipeline.py`）：create_crd 失败原先被 `print(e)` 吞掉、argo_id 照常回写（假成功，本日排障浪费半小时）；现直接上抛，视图侧渲染错误页、celery 侧 logging.error+告警。回归测试 `myapp/tests/views/test_pipeline_run_raise.py`。
- **平台任务机制备注**：REST PUT `/pipeline_modelview/api/<id>` 改 dag_json 不建 Task 行（Task 由前端逐节点 POST 创建，run 时 no task 需 API 补建）；task.command 非空即整体覆盖模板 entrypoint（`overwrite_entrypoint` 是死字段）；vision 编排器节点须拖拽进画布（点击无效）、REST 保存走 `/pipeline_modelview/api/`、dag_json 需传 JSON 字符串。
- **usql `.env-usql` 已配置**（项目根，chmod 600，gitignore 已提交）：别名 `dev_mysql`，DSN 由 .env.local 的 MYSQL_URL/JDBC 前缀+query 参数剥离后拼接。
- **venv 依赖坑（2026-12-26 批次实现记）**：openai 1.34.0 与 httpx 0.29.0 不兼容（`Client.__init__() got unexpected keyword 'proxies'` 构造即崩）——LLM 调用算子用 requests 直连 `/chat/completions`，Dockerfile 兜底钉 `httpx<0.28`；B3 为 llm-safe-stream 测试装了 fastapi/uvicorn/httpx/email-validator(≥2.0)，已验证主应用不破（chat 域回归绿）。dev 库 `alembic_version=c3d4e5f6a7b8` 链外（老问题）：新迁移经 upgrade 不生效，schema 变更需 dev 库直接 ALTER（issue#3 与 M9 chat 开关列均此先例）+ 保留迁移文件。
## 2026-12-27 遗留问题批次踩坑（BUG-007 镜像层损坏）

- **docker daemon 全局代理（127.0.0.1:10086）对 GB 级大层传输污染**：model_convert 的 nvidia/cuda base 2.51GB 层两次独立下载（build resolver + docker pull）同层损坏（`magic number mismatch`——层内容被 JSON 错误体替换）；小层不受影响。修复：`/etc/docker/daemon.json` 的 no-proxy 加 6 个国内 mirror 域名（mirror 直连后 11GB base 完整落地，备份 `daemon.json.bak-20261227`）。诊断口诀：**同层复现损坏两次 = 链路问题非偶发**，直接 `curl -r 0-15` 抓 blob 头部看内容形态（gzip magic `1f 8b` vs JSON 文本）即可定性。
- **构建上下文以官方 build.sh 为准**：`job-template/job/*/build.sh` 的约定是上下文=job-template 根（`COPY job/<name>/` 相对根解析），label-studio-import 例外（算子目录）。手写循环批量构建时不要自行推导 CTX。**已交付 23 项镜像的统一构建脚本固化在 `job-template/build-images.sh`**（22 个用户自建算子镜像 + 1 个 label-studio 上游转推；人工执行，`--list` 看清单、传算子名单选构建、`--no-push` 只构建、`BUILD_PROXY=` 可禁代理）。
- **镜像修复验收口径**：重推后必须「`docker rmi` 删本地 → 全量 pull 回来（逐层 sha256 校验）→ 容器内 import 冒烟」三步，只看 `Image is up to date` 不算数（只比 manifest 不重拉层）。
- 重启 docker daemon 的安全清单：容器 restart policy=unless-stopped 会自动回来（airflow/label-studio 均验）；k3s 独立管理 containerd（override.conf 指向 `/run/k3s/containerd/containerd.sock`）不受影响；改 daemon.json 前备份。

## 2026-12-25 issue 修复（#1–#4）踩坑

- dev 库 `alembic_version` 当前为 `c3d4e5f6a7b8`，不在仓库 `myapp/migrations/versions/` 的迁移链内（仓库 head 为 `a1c2d3e4f5a6`），`myapp db upgrade` 无法自动跑通。本次 `dataset`/`model` 的 (name,version) 唯一约束（迁移文件 `d4e5f6a7b8c9`）改为直接在 dev 库用 ALTER 应用到现有库，同时保留了模型 `__table_args__` 与迁移文件/单测。
- `.env-usql`（usql DB 配置，含密码）已加入 `.gitignore`。
- 本工作区（orca 独立 worktree）不带 `.venv`/`.env.local`，跑测试时需临时软链主工作区 `/home/humphery/workspace/humphery755-dev/cube-studio` 的对应文件。

## B8 基础能力批次踩坑（2026-12-27）

- **create_db.py/check_tables.py 必须自包含**（不 import myapp 包）：两者是 entrypoint 里应用 boot 之前的预检脚本，`from myapp.xxx import` 会拉起整个 Flask 应用（1s+、依赖 Redis/DB 才能跑）；历史契约还有「模块级入口调用」（admin/test_create_db 靠 exec_module 驱动初始化），去掉会红 4 例。方言判定逻辑两脚本各自独立（改动需对齐）。
- **后端 translations 的 messages.po 是 0 字节空骨架**（a7dcf92 迁入即空，设计文档「po 源在库」与实际不符）：pybabel compile 对空 po 报 fuzzy skip 不产出 .mo；run.sh compile_translations 按 `[ -s po ]` 跳过空骨架（幂等不空转），首个真实翻译条目落地即自动生效。
- **迁移链序号口径**：「迁移 12/18」= 从 base 起链序第 12/18 个（7227cb38c9b1/40e1215ccbd6，仅这两个用 mysql.* 方言类型）；8feab47444dc 等其余 mysql.* 迁移（MEDIUMTEXT/InnoDB 参数）未条件化，from-scratch PG 迁移链未认证（环境受限档，待 PG 实例）。另 dev 库 alembic_version=c3d4e5f6a7b8 而 B5 又加了 c5d6e7f8a9b0 新迁移（双 head 未合并），schema 变更仍走 dev 库直改。
- **test_sqllab_kill.py 曾假通过**：`if __name__ == '__main':`（少一个下划线）导致 23 例从未执行、退出码 0；已修并全绿。新测试跑完必须看到「Ran N tests」行才算真执行。
- **istio TLS 部署口径**：`install/kubernetes/gateway-tls.yaml`（443 SIMPLE TLS，credentialName=kubeflow-tls-certs）；业务 URL scheme 由 `myapp/utils/url_scheme.py` 推导（X-Forwarded-Proto 优先，多级取最外层）；`ip` 列/`node_port_url` 等 ip:NodePort 直连入口保持 http（NodePort 端口无 TLS，按请求 scheme 会产出打不开的 https 链接）。

## B7 notebook 族批次踩坑（2026-12-27）

- **jupyter token 存 expand 不加列**：G4-1 token 存 `notebook.expand['jupyter_token']`（无迁移/无 dev 库 ALTER）；存量 notebook 在 reset/entry 时 `ensure_jupyter_token` 补生成，name_url 对无 token 存量行不附带 `?token=`（老 pod 行为不变）。NO_AUTH env 已从两处 pod 下发移除，启动命令改 `--ServerApp.token=$JUPYTER_TOKEN`。
- **flask g 在测试里不能 patch view 模块的引用**：`log.py` 的 `@event_logger.log_this` 装饰器自己 `from flask import g`，patch `myapp.views.view_notebook.g` 管不到它——测试须在 `test_request_context` 内直接 `flask_g.user = SimpleNamespace(id=..., get_id=lambda: str(id), is_admin=...)`（装饰器要调 `g.user.get_id()`）。
- **G4-2 提醒去重语义**：`ENABLE_JUPYTER_EXPIRY` 默认 3 天 < 提醒窗 7 天，「过期前 N 天提醒」按字面实现会对所有存活 notebook 每日重复推送——实现为 `expand['expire_reminded']` 按 deadline 去重（每周期一次，续期后 deadline 变化自动重新武装）；查询 `changed_on < remind_before` 是超集粗筛，Python 侧再精确判窗。
- **跳板机用户名歧义裁决**：`<notebook名>-<owner>` 中 notebook 名本身可含 `-`（默认就是 `user-xxxx` 形态），router.py 用 `rsplit('-', 1)` 取最后一段为 owner；归属校验在路由层（notebook 行不存在/owner 不匹配/expand status=offline 一律拒绝并 WARN 日志）。OS 账号与登录名同名（`router.py sync-users` 按 notebook 表批量 useradd），sshd `ForceCommand ... forward %u` 转发，端到端加密到 notebook sshd。
- **G4-3 项目组机器选择控件落点**：项目组编辑表单即 `view_team.py` 的 `expand_columns['expand']`（FAB expand 展开机制，`to_expand` 自动回写 project.expand JSON，`Project.node_selector` property 既有链路直接消费）；数据源描述指向机器管理页 `/node/api/list`（choices 静态化会陈旧，故为 StringField 多值分号分隔，裁决记 README/describe）。notebook 侧 `get_node_selector` 由「完全平台决定」改为用户选择与项目组约束取交集。
- **kustomize configMapGenerator 引文件**：jumpserver 的 router.py/sshd_config 经 `configMapGenerator.files` 直接嵌文件内容（改脚本后 `kubectl apply -k .` 即生效），不必维护 configmap.yaml 里的手抄副本；`disableNameSuffixHash: true` 让 deployment 的固定名引用成立。

## BUG-008 回归与 dev 事件链踩坑（2026-12-29）

- **dev 环境 run.sh 不起 watch_workflow/celery**：BUG-008 事件链（watch 落 workflow 表 + beat reconcile 每 2 分钟校正异常等待态）在 dev 验证需手动起两个进程，且都要 source .env.local 并推导环境变量（config.py 只认 `REDIS_HOST/REDIS_PORT/REDIS_PASSWORD`，不认 `REDIS_URL`；`.env.local` 无 `ENVIRONMENT` 键，watch_workflow 无它会 `exit(1) no cluster`）：
  - watch：`ENVIRONMENT=dev KUBECONFIG=install/docker/kubeconfig/dev-kubeconfig python myapp/tools/watch_workflow.py`
  - celery：`celery -A myapp.tasks.celery_app:celery_app worker -B`——**必须带 `:celery_app` 实例名**，只写模块名会解析到 Flask `app` 报 `AttributeError: 'Flask' object has no attribute 'user_options'`
- **构造失败任务回归 reconcile 的平台原生方式**：task 用「自定义镜像」模板（job_template id=1，`CUSTOMIZE_JOB`），args 带 `images` 参数指向不存在的 tag（make_container_template 里「模板配置了 images 参数就用它」）→ pod ImagePullBackOff → reconcile 落 Failed。task 的 args 会被 `validate_task_args` 按模板参数定义过滤——不支持的键会被丢掉，必须用带 images 参数的模板。
- **task API 创建必须带 resource_memory/resource_cpu/resource_gpu**：pre_add 里 `item.resource_memory.upper()` 对 None 崩 500（列默认值 marshmallow load 不自动填）。
- **`flask init` 对已存在 pipeline 不补 task**（create_pipeline 的 `else: return` 既有语义）：种子 pipeline 的 task 被删后 init 无法自愈，只能按 `init-pipeline.json` 手动 INSERT（「add pipeline xxx」日志是循环体的无条件打印，不代表真的新增）。
- **task 列表 filter 用 `?q=` 查询参数易失配**：baseApi list 的 q 参数格式严格（filters/opr），失配时静默返回全量——批量删除前务必先验证过滤结果只含目标行，勿用 curl 盲删。
- **前端 dev server 与 run.sh dev start 后台任务生命周期绑定**：后台任务被 kill/超时时 npm start 连带死亡（8080 flask 也会停），回归后如需页面要重跑 dev start。

## Web 控制台巡检与前端迁移踩坑（2026-12-30）

- **worktree 里 `./run.sh dev start` 会被 `verify_host_paths` 拦下**：宿主 `/home/myapp/myapp`、`/cube-studio/aihub` 符号链接指向 main 主检出，重指会影响另一会话正在跑的实例。隔离起法：自写脚本复刻 `load_env_file`/`derive_backend_env`（run.sh:236-321）后直接 `flask run --port 8085` + `PORT=3015 PROXY_TARGET=http://localhost:8085 npm run start`；`/tmp/cubestudio-dev` 是所有检出共享的运行目录，别让 run.sh 覆盖其中的 pid 文件。8081/8090 已被占用。
- **dev 登录**：`AUTH_TYPE=AUTH_OAUTH` 下 GET `/login/` 直跳 Authentik（redirect_uri 绑定 8080，换端口报 Redirect URI Error）；自动化用 `POST /login/`（username/password 表单通道，admin/admin）拿会话，cookie 在 localhost 各端口间共享。
- **浏览器**：gstack browse（`~/.claude/skills/gstack/browse/dist/browse`）本机无头可用、零下载；chrome-devtools MCP 因 profile 被另一实例占用而连不上。
- **antd 4.24.16 弃用 API 已全量迁移**（Menu items / Dropdown menu / Modal·Drawer open / Tabs·Steps items），旧写法在 4.24 仍可用但输出 console error。`hidden` 的 `Menu.Item` 改为不渲染（rc-menu 把 hidden 透传成 `<li hidden>`，行为等价）。
- **脚本写文件先拼内容再 open**：Python `open(path,'w').write('\n'.join(lines))` 会先截断文件，join 报错就留下 0 字节文件（本轮 ADUGTemplate.tsx 因此被清空，靠 `git show HEAD:path` 恢复）。按行号替换的迁移脚本必须先构造好完整内容再一次性写。
- **innerRoute 菜单契约**：菜单 `name` 必须等于 `routerConfig.tsx` `innerDynamicRouterConfig` 的 `key`，否则 `formatRoute` 回退 `ADUGTemplate` 并请求 `${url}_info`（机器管理因此空白页）；`test_home_menu.py` 有守护用例。
- **EchartCore 用 ref 持有实例**（挂载 init / 卸载 dispose / option 变化 `setOption(notMerge)`），不要再用随机 id + `getElementById` 反复 init。

## 标注平台桥接与 docker 事故（2026-12-31）

- **host docker 依赖 k3s containerd**：`dockerd --containerd=/run/k3s/containerd/containerd.sock`；宿主 `k3s.service`（disabled，12-30 19:49 停）停掉后 `docker exec/cp/run/restart` 全部报 `connection refused`，而 `ps/inspect` 仍正常（状态来自 dockerd 自己的 DB）。**切勿单独拉起 containerd 试图恢复**：新 containerd 会把既有 shim 判为断开并清理，直接杀掉运行中容器（本轮 LS/k3d/airflow 因此中断约 6 分钟）。正确恢复：`sudo systemctl start k3s` → `sudo systemctl restart docker`（dockerd 重连后纠正陈旧的 Running 状态）→ `docker start <容器>`。k3s 当前保持运行（docker 的 containerd 后端），是否长期保留由用户定。
- **标注平台 dev 桥接（不切子路径）**：设计 §7.3「dev 指向宿主机实例 8090」落地为跨源 iframe——`.env.local` 设 `LABEL_STUDIO_URL=http://localhost:8090/`（`LABEL_STUDIO_HOST` 保持 `http://localhost:8090`），`IframeTemplate` 用接入状态端点返回的 `entry_url` 作 iframe src；LS 侧两项配置即可：`CSRF_TRUSTED_ORIGINS`（可信源 Origin 的 POST）与 `ALLOWED_FRAME_ANCESTORS`（LS 仓库 nginx 入口脚本把 XFO 换成 CSP frame-ancestors，经 compose 挂载脚本免重建镜像生效）。localhost 跨端口同站，cookie 可用；127.0.0.2 与 localhost 跨站会丢 cookie。子路径方案（`LABEL_STUDIO_HOST=.../labelstudio`，镜像入口脚本自动给 nginx location 加前缀）会让 fork 的 OIDC 失效（`absolutify` 不补脚本前缀、登录模板硬编码 `/oidc/...`、`LOGIN_URL` 字面量），未采用。
- **LS 容器重建**：`docker compose -f docker-compose.local.yml up -d` 需 `IMAGE_REGISTRY`（在 LS 仓库 `.env.local`，不在 `.env`）；`mydata/.env` 持久化了 SECRET_KEY，重建不丢会话；LS 仓库改动（入口脚本/compose/.env）未提交。
- **k3d 集群**：数据在宿主机 `/home/humphery/workspace/humphery755-dev/k3d/k3s/data/server-0`（bind mount），容器重建不丢；宿主 `/` 盘 90% 占用会让 kubelet 持续报 image GC 失败（阈值 85%），属噪音。
- **bundle 重建**：`npm run build`（`APP_ENV=frontend` → `BUILD_PATH=../static/appbuilder/frontend`）会清空产物目录，`distChat` 必须先 `cp -a` 备份再拷回；不要跑 `npm ci`（失败会毁掉现有 node_modules）。重建后旧 hash 文件显示删除、新文件被 gitignore，发布前由用户确认后 `git add -f`。
- **`test_auth_type_config.py::test_default_is_auth_db` 在 source .env.local 后必失败**（`.env.local` 设 `AUTH_TYPE=AUTH_OAUTH`），`unset AUTH_TYPE` 后 7/7。
- **fork-ts-checker 偶发 SIGSEGV**（dev server 热重编译时），重启 dev server 即恢复，以 `npx tsc --noEmit` 为准。
- **隔离实例登录**：`/login/api/?token=admin` 取会话；未登录时页面 302 到 Authentik，8085 端口的 redirect_uri 未登记会报 Redirect URI Error（cube-studio provider 只登记了 `http://localhost:8080/oauth-authorized/authentik`）。

## 集群接入初始化与 workspace 路径（2026-12-31）

- **workspace 宿主机路径可配**：`.env.local` 的 `WORKSPACE_HOST_PATH`（默认 `/data/k8s/kubeflow/pipeline/workspace`）。`myapp/config.py`、`overlays/config/config.py` 与 5 处业务代码（project / model_dataset / model_train_model / view_chat / py_k8s）都读它，不再写死；单测 `myapp/tests/utils/test_workspace_host_path.py`（需先 `source .env.local`）。
- **平台契约：后端与所有节点必须看到同一份 workspace 目录**（后端直读宿主机路径；notebook/pipeline/service 共享同一 `/mnt/<user>`）。按 ns/节点隔离的 local-path 动态卷会让示例下发、数据集/模型下载、chat 知识库、NNI 日志静默对不上——所以 workspace 只能用共享同一目录的静态 hostPath PV。k3d 节点容器默认看不到宿主机 `/data/k8s`（实测 `docker exec … ls /data/k8s` 失败），需 `k3d cluster create -v <路径>:<路径>@server:0`；多节点/远程用 NFS/CephFS 同路径挂载。
- **接入新集群**：`install/kubernetes/k8sinit.sh install --kubeconfig <文件>`（`uninstall` 反向彻底清理），见 `--help`；行为测试 `bash tests/k8sinit_test.sh`。不再部署 minio（仓库 minio 清单已删除），对象存储统一对接外部 s3。
- **k3d 平台接入用扩展参数 profile**（2027-01-02）：`~/workspace/humphery755-dev/k3d/k3d.sh` 保持通用（同目录 `.env.local` source 加载 + 通用数组扩展点 `K3D_EXTRA_CREATE_ARGS`，追加到 `k3d cluster create`）；cube-studio 所需参数写在 `.env.local` 的该数组里：① `-v /data/k8s/kubeflow/pipeline/workspace:<同路径>@server:0`（与后端共享 workspace，创建集群前需 `sudo mkdir -p ... && sudo chown $USER:$USER ...`）；② `-v /etc/ssl/certs/ca-certificates.crt:...@server:0`（节点容器信任内网自签仓库）；③ `--port 30080:30080@server:0`（主网关映射宿主，对应 k8sinit 默认 `--gateway-nodeport 30080`；8080 网关不映射宿主 8080——被 dev flask 占用）；④ `--k3s-arg "--kube-apiserver-arg=service-node-port-range=8080-32767@server:0"`（istio 清单固定 nodePort 8080，k3s 默认 30000-32767 拒建；下界卡 8080 避免自动分配落节点低端口）。`k8sinit.sh` install 时用 server dry-run 预检 8080 在 NodePort 范围内（范围不含 8080 提前 die 并提示改法；已占用视为合法；uninstall 不预检）。旧集群需 `./k3d.sh delete && ./k3d.sh create` 才生效。
- 未随环境变量改的部分：数据集下载走 `myapp/static/mnt` 符号链接（指向默认路径）与 prod `overlays/config/entrypoint.sh` 的 `ln -s`，非默认路径需同步重指。

## k3d 集群重建后的平台接入数据（2027-01-02）

- **集群重建后同步三处接入数据**：① 凭证文件 `install/docker/kubeconfig/dev-kubeconfig`（容器路径 `/home/myapp/kubeconfig/dev-kubeconfig`，`/home/myapp/kubeconfig` 是指向该目录的符号链接）：直接拷贝 k3d.sh 维护的共享 kubeconfig `/home/humphery/workspace/humphery755-dev/k3d/k3s/config/kubeconfig.yaml`（server 已由 k3d.sh sed 为 `https://127.0.0.1:<k3d serverlb 动态端口>`；本次重建后为 40241，该端口每次重建随机变化，看 `docker ps` 里 k3d-dev-cluster-serverlb 的 6443 映射，别用 `k3d kubeconfig get` 的 `0.0.0.0`）；② `myapp/config.py` 的 `CLUSTERS.dev.HOST` = `127.0.0.1:30080`（istio 网关 NodePort 30080 经 k3d `--port 30080:30080@server:0` 映射到宿主机；k8sinit.sh print_entry 约定入口带端口时写 `ip:port`；HOST 是 web 入口，和 kubeconfig 里 server 的集群 API 地址是两回事）；③ DB 不用改（project 表 `public` 行 `expand.cluster='dev'`，集群名没变）。
- **生效验证**：改完 kubeconfig 不用重启 flask（K8s 客户端每次构造都从文件加载，verify_ssl=False）；`config.py` 改动 dev 下 flask --debug 自动热重载。登录后 `GET /cluster/api/list` 应返回 dev `reachable:true, ready:1`；`curl http://127.0.0.1:30080/` 返回 404 表示 istio 网关在监听。
- 新集群运行侧由 k8sinit install 重新初始化（7 ns、hubsecret、静态 workspace PV/PVC、istio/argo/volcano/training-operator/spark/paddle；对象存储统一对接外部 s3：从环境变量或 `.env.local` 读 `S3_ENDPOINT`/`S3_BUCKET`/`S3_REGION`/`S3_ACCESS_KEY`/`S3_SECRET_KEY`，在业务命名空间创建 `s3-cred` Secret 并 patch `workflow-controller-configmap` 的 artifactRepository；不再部署 minio）。
- 上文 2026-12-24/25「k3s 已纳管进平台 dev 集群（127.0.0.1:6443）」是已销毁旧集群的历史记录，现行接入以本条为准。

## 2027-01-02 主链冒烟回归与 k3d 环境踩坑

- 执行记录见 `docs/测试用例/AI数据全生命周期-执行记录-2027-01-02.md`（★14 条：11 PASS、LOOP-01 存储视图缺失 BUG-024、LOOP-03 被节点 SIGBUS 阻塞 BUG-025、Prometheus 未部署致流量指标无法执行）。
- **手动起 dev 辅助进程**：celery 必须 `-A myapp.tasks.celery_app:celery_app`（含 `-B` beat 才有定时实例生成）；watch_workflow 用 env 推导后 `python myapp/tools/watch_workflow.py`（推导脚本可参考 `/tmp/e2e/env_launcher.py`：读 `.env.local` 生成 MYSQL_SERVICE/REDIS_*）；`flask init` 不存在，初始化入口是 `myapp/bin/myapp init`（`flask` 无此命令）。
- **任务编排契约**：FAB POST `/task_modelview/api/` 必须带 resource_memory/resource_cpu/resource_gpu/node_selector/timeout/retry/skip/expand/org（否则 pre_add 500）；PUT `/pipeline_modelview/api/<id>` 的 `dag_json` 传一层 JSON 字符串（`{"dag_json": json.dumps(dag)}`，再套一层会 500 `'str' object has no attribute 'keys'`）；`run_pipeline/<id>` 后需 watch+celery 才会落 workflow 状态；定时调度由 celery beat `task.make_timerun_config`（每 5 分钟）按 `cronjob_start_time` 补录生成 RunHistory，`max_active_runs` 限制并行数（多余排队），并行配额超限才是拒绝提示。
- **本机 pip / docker build 下载随机损坏（2027-01-02 实测）**：容器内 pip 与宿主 pip 下载大 wheel 多次 sha256 与索引不符（每次不同的 Got 值），同 URL curl 下载两次均正确；关 zswap 无效 → 大依赖构建用"宿主 `pip download`（校验重试）+ BuildKit `RUN --mount=type=bind,source=wheels,target=/wheels pip install --no-index --find-links=/wheels`"。`build-images.sh` 默认 BUILD_PROXY=10086 下拉 pypi 会挂死，用 `BUILD_PROXY=` 直连（脚本 `:-` 空串仍回退默认值，需手动 docker build）。
- **k3d 节点内 ml-process 镜像 SIGBUS（BUG-025 未解）**：k3s pod 内 ml-process:20261225 `import sklearn`（及 xgboost/lightgbm/catboost/statsmodels）1 秒内 exit 135；numpy/pandas/scipy 正常；宿主 docker 同镜像同命令训练成功；同节点 data-process（同 sklearn 1.5.2）正常；删节点 crictl/ctr 镜像+content+snapshot 重拉仍复现 → 节点侧环境故障，不阻塞其它镜像。ml-process 修复版（`--algorithm` 非必填）在 01:59 曾在节点跑通，之后坏。
- **ml-server 推理镜像**：`images/serving/ml/`（Dockerfile 的 pip index 已改 tuna）；构建推私有仓库 `ml-server:20270101`；server.py 与 mlserver 1.5.0 的三处兼容（ModelParameters 从 mlserver.settings 导入、ModelSettings 要 implementation 类路径且 version 在 ModelParameters、predict 直接 DataFrame 调 `_runtime._model` 并适配 ml-process bundle dict）；`INFERNENCE_IMAGES['ml-server']` 与 overlay config 已改走 `REPOSITORY_ORG`（`IMAGE_REGISTRY`）解析私有仓地址。推理部署时 `cluster.HOST` 为 loopback 会被 `view_inferenceserving.py` 过滤（不再生成非法 externalIPs）。
- **k8sinit.sh 新增**：`prepare_workspace_host_dir`（宿主机 workspace 目录存在但当前用户不可写 → install 提前 die 给 `sudo chown` 命令；本次重建后目录 root 属主致上传 PermissionError）与 `--extra-pull-secret <名>=<仓库地址>`（为平台 repository 表其它 hubsecret（如私有仓库对应的 secret）在各 ns 建拉取 secret；已现场补建 6 ns）。`bash tests/k8sinit_test.sh` 131/131。
- **模板补齐**：`myapp/init/init-job-template.json` 新增 `model-predict`（ml-process `--mode predict`，参数 --model_path/--test_data/--output，DB id 849）；`myapp init` 同时补了种子缺失的 `automl-train`。
- 回归通过的单测：`test_quota_management.py` 14/14、ml-process `Ran 22 tests OK`、`test_k8s_overlay_sync` 4/4、`tests/k8sinit_test.sh` 131/131。
