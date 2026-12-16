# 追赶商业版 · Phase 1 设计（数据集 → 机器学习/深度学习 → LLM）

> 日期：2026-12-15。授权：用户选择方案 A（三档各做一个可验收闭环），并指示无人值守模式自主推进（含实现）；最终目标为开源版功能追上商业版。
> 输入：`docs/功能核查/`（缺口基线）+ `09-迁移实施记录.md`/`10-遗留问题处理记录.md`（迁移后现状）。

## 1. 意图与背景

- **意图**：以核查缺口为清单，按用户指定优先级（数据集 → 机器学习/深度学习 → LLM）补齐开源版，逐步追上商业版宣称的功能全集。
- **背景**：两轮历史资产迁移/清理已完成，history 能恢复的资产全部落库。剩余缺口分两类：
  1. **平台链路缺口**（改 myapp 平台代码）——数据集档主体：样本上传无端点、`preview` 接口返回写死的占位数据、sqllab 对 clickhouse/hive/presto 不执行却把任务标 success（假成功缺陷）；
  2. **商业版切除且 history 全史无源**（只能自研）——ML/DL 档主体：特征处理 23 个算子、README 宣称的传统 ML 算法族、超参搜索；LLM 档：chat 多模态分支调用不存在的方法（运行即 AttributeError）、ChatLog 落库代码被注释、无问答记录/反馈 API。

## 2. 目标 / 非目标 / 反目标

**目标（Phase 1 三档闭环）**

- 数据集档：平台内直接上传样本文件；表格数据集一键探索给出真实列统计与数据预览；sqllab 已注册引擎真实执行、失败时明确失败。
- ML/DL 档：特征处理 23 算子 + README 宣称的传统 ML 算法族（含超参搜索、模型评估）可运行（launcher + 镜像配方 + 种子契约）；TensorBoard 可作为内部服务部署。
- LLM 档：chat 多模态分支按 OpenAI 兼容协议真实调用（未配置时明确报错而非崩溃）；问答落 ChatLog 并可查询/反馈/删除；支持系统提示词。

**非目标（本阶段不做，进路线图后续阶段）**

- 达梦数据库、数据分析建模 UI（L43-1 剩余子项）；sqllab 远程 kill。
- GPU 共享/vGPU、RDMA、多厂商资源名下发（依赖 k8s 运行时，本环境不可验证）。
- 大模型网关 sidecar、AIHub 商业应用、计费/租赁族、RBAC/多租户、多语言 8 国。
- 模型格式转换/量化/蒸馏/压缩（Phase 3）。
- distChat 前端改造（预构建资产无源码，多窗口/复制等前端交互不在本阶段）。
- 镜像构建产物推送到远程仓库（部署动作，需仓库凭证）。

**反目标（哪怕技术可行也不接受）**

- 任何假成功/空实现/静默降级（sqllab 假成功正是本次要消除的典型）。
- 不可验证的改动（如无法构建验证的镜像内容变更）。
- 为凑功能引入吞异常或性能损失的 workaround。

## 3. 约束

- 工程铁律：解决根因、禁 catch-and-swallow、禁静默降级、系统错误与业务降级严格区分、文件 ≤1000 行、模块化、注释按业务语义、数据库操作走 usql skill（应用自身迁移/初始化走 alembic 与 `myapp init`）。
- 环境限制：无 k8s（算子/服务实际调度不可验证）；dev 后端/前端跑宿主机（flask 8080 + .env.local 的 MySQL）；Redis 处于 MISCONF 写故障（环境问题，不做代码兜底）；远程基础镜像拉取需联网（代理可用时才尝试 docker build）。
- 工作树存在上一会话未提交的 WIP（run.sh/前端/迁移测试等 14 文件），**不触碰、不提交**；用户未要求 commit，本阶段全部改动停留在工作树，由用户验收后自行提交。前端 bundle 因此**不重建入库**（构建会把 WIP 源码编译进产物，等于变相提交他人未验收代码）——bundle 重建延后到 WIP 落库后，已记入 MEMORY.md。
- 种子装载为 add-only（`cli.py create_template` 更新路径被注释），存量 DB 行不会随 JSON 变化——需显式更新通道（见 §6.4）。
- 测试规范：unittest（`test_*.py`），迁移测试用 sqlite 内存库（对齐 `myapp/test_migration_b7c4e1a9d2f3.py`）。

## 4. 追上商业版路线图

| 阶段 | 范围 | 状态 |
|---|---|---|
| Phase 1 | 本设计：数据集链路 + ML/DL 算子族 + chat 修复 | 本次 |
| Phase 2 | 推理服务域：在线测试（L63-12）、多版本回滚（L63-6）、定时伸缩容（L63-10）、pipeline 端口监听（L49-8）、模板参数子类型 project/select2（L56-1） | 待立项 |
| Phase 3 | 大模型域：网关 sidecar（限流/JWT/黑白名单等 12 项）、llama-factory 微调、量化/评估/剪枝、分布式 vllm（L78-2/8、L79-1、L80-1） | 待立项 |
| Phase 4 | AIHub 实体化（一键转 notebook/pipeline/部署）、标注平台对接启用、算力租赁计费族 8 菜单 | 待立项 |
| Phase 5 | 基础能力：PG 元数据库迁移、HTTPS、存储盘管理、notebook 自动清理/续期/密码、国产卡适配、notebook 镜像 TensorBoard 插件 | 待立项 |

## 5. 档 1：数据集（L44-1、L43-1、L50-2 残项）

### 5.1 样本文件上传

**后端**（`view_dataset.py` + 新模块 `myapp/utils/dataset_files.py`）：

- 端点：`POST /dataset_modelview/api/upload_file/`（multipart，字段 `file`，单文件）。
- 存储：`<static根>/mnt/<username>/dataset-upload/<YYYYmmddHHMMSS>_<secure_filename>`；返回 `{"status":0,"result":{"path":"/mnt/<username>/dataset-upload/<文件名>","size":<字节>}}`，该 path 可直接填入数据集 `path` 字段（`pre_add` 的存在性校验走同一 static 解析，天然通过）。
- 校验（全部为显式 4xx 错误，不静默）：
  - 文件名清洗后非空；后缀白名单 `png/jpg/jpeg/txt/csv/tsv/json/jsonl/wav/mp3/mp4/zip/gz`（不收 html/svg——上传目录经 `/static` 对外可服务，白名单防 XSS/可执行文件）；
  - username 正则 `^[A-Za-z0-9_.-]+$`（防路径穿越）；
  - 大小上限 `conf['DATASET_UPLOAD_MAX_MB']`（默认 500），流式分块写入，超限删除半成品并返回 413。
- 前端：新页面 `myapp/frontend/src/pages/DatasetUpload/`，路由 `/datasetUpload`（注册进 `innerDynamicRouterConfig`，模式对齐 `/dataSearch`）；antd Dragger 上传、展示已传文件列表与可复制的 `/mnt/...` 路径。home.py「媒体数据」分组新增 innerRoute 菜单「样本上传」；数据集 `path` 字段描述里的 notebook 上传链接改为指向该页面。

### 5.2 表格数据一键探索 + preview 真实化

**后端**（`myapp/utils/dataset_files.py` 提供，`view_dataset.py` 接线）：

- 新端点 `GET /dataset_modelview/api/explore/<dataset_id>?rows=50`：
  - 定位数据集 → 逐行解析 `path`（经 static 根映射到本地：`/mnt/x` → `static/mnt/x`）；目录则按既有约定取 `data.csv`；取**第一个**可读表格文件（.csv/.tsv/.json/.jsonl）。
  - 输出：数据集元信息 + 文件清单 + `shape` + 每列 profile（dtype/non_null/missing_rate/nunique；数值列 min/max/mean/median/q25/q75/std；非数值列 top5 频次）+ head 行（默认 50，上限 500）。
  - 边界：非表格数据集（压缩包/图片等）→ 明确 message「未找到可读表格文件，无法一键探索」；文件超过 `conf['DATASET_EXPLORE_MAX_MB']`（默认 200）→ 明确报错（不做静默抽样）；权限同 download（非公开数据集仅 owner/admin）。
- `preview(name, version, segment)` 真实化：**保持原返回结构**（`rows[].row_idx/row/truncated_cells`），用真实 head 行填充；单元格 >200 字符截断并记入 `truncated_cells`；修复 `icon_html` 里指向 `/preview/dataset/<id>` 的错误路径。
- 前端：新页面 `myapp/frontend/src/pages/DatasetExplore/`，路由 `/datasetExplore`（query: `dataset_id`）；元信息 + 列统计表 + 数据预览表（复用 TableBox/LoadingStar 既有组件）。入口：数据集列表 `icon_html` 的链接由占位 JSON API 改指该页面。

### 5.3 sqllab 引擎真实执行（消除假成功）

**`myapp/utils/sqllab/base_impl.py handle_task` 重构**：

- 抽出纯函数 `execute_query(engine_arg1, engine_uri, sql) -> DataFrame`（放 `myapp/utils/sqllab/query_exec.py`）：
  1. 校验 `engine_arg1 ∈ {mysql, postgres, clickhouse, hive, presto}`（未知引擎 → 抛错）；
  2. `create_engine(uri)`，校验 SQLAlchemy dialect 与引擎标签一致（防「标签点 clickhouse、串是 mysql」的错配）；
  3. `pd.read_sql_query` 执行并返回 DataFrame。
- `handle_task` 对**所有引擎**走该函数 → 写结果 CSV → success；任何异常走既有 failure 路径（status=failure + err_msg）——「不执行却标 success」的缺陷即被消除。
- 引擎清单收敛：移除 `impala`（无驱动、README 未宣称，保留即诱导假成功）；`presto` 补依赖 `presto-python-client`（PyHive 的 presto dialect 需要）；clickhouse-driver/pyhive 已在 requirements。`stop()` 远程 kill 维持现状（README 未宣称）。
- **配套根因修复**：`sqllab_config` 用历史成功记录的 `engine_arg1` 回填下拉（`view_sqllab.py:105-107`），引擎清单移除 impala 后该处会 KeyError 并被外层吞掉、导致该用户全部引擎历史 URI 消失（builder check Q6）。循环须过滤为已知引擎（`if success_uri[0] in all_uri`），使引擎清单演进不再触发静默降级。
- 配套：`install/docker/requirements.txt` 与 dev venv 同步安装。

### 5.4 数据集算子种子小修（L50-2 残项）

- `dataset` 模板 `--src_type` choices 增加「魔塔」（launcher 已支持 modelscope，缺下拉项）；`job-template/job/dataset/build.sh` 镜像 tag 对齐种子引用的 `20250301`。两条种子加 `force_update`（见 §6.4）。

## 6. 档 2：机器学习/深度学习

### 6.1 特征处理算子族（23 个，L51-1~23）

**实现形态**：新目录 `job-template/job/data-process/`，沿用商业版「单 launcher + `--process_type`」契约（init 种子的 command 本就长这样）。

```
job-template/job/data-process/
├── launcher.py          # CLI 解析 + 分发（entrypoint）
├── processors/          # 算子实现，按域分文件（每文件 <400 行）
│   ├── __init__.py      # process_type → 函数注册表
│   ├── cleaning.py      # drop_duplicates/drop_high_missing/drop_stablize/fill_missing/outlier_detection
│   ├── encoding.py      # one_hot/objective_process
│   ├── stats.py         # calculate_metric/calculate_correlation/feature_importance
│   ├── transform.py     # data_tranform/standardize_normalize/discretization/feature_combine/pca/dimension_reduction/hadamard_multiply
│   └── reshape.py       # union_join_data/run_sql/sort/index_process/data_split/sample
├── table_io.py          # 读表（csv/tsv/json/jsonl，--input 兼容多值/JSON数组/逗号分隔）与写表
├── Dockerfile / build.sh / README.md
└── tests/               # 23 个算子逐一断言（正常路径 + 异常路径）
```

**统一 CLI 契约**：`--process_type`（必填，取值即种子 `--process_type` 值）+ `--input`（一个或多个表格）+ `--output`（输出 CSV；`data_split` 的 row_split 模式下为目录）。异常直接抛（退出码非 0）。

**23 算子参数表**（种子 `job_template_args` 的内容来源）：

| process_type | 独有参数（默认值） | 说明 |
|---|---|---|
| drop_duplicates | `--subset`(全部列)、`--keep`(first) | 去重，keep 支持 first/last/none |
| drop_high_missing | `--threshold`(0.5)、`--columns` | 删除缺失率超阈值的列 |
| drop_stablize | `--threshold`(0.95)、`--columns` | 删除单一值占比超阈值的列 |
| fill_missing | `--strategy`(mean)、`--fill_value`、`--columns` | mean/median/mode/constant/ffill/bfill |
| one_hot | `--columns`(必填)、`--drop_first`(false)、`--max_categories`(20) | 枚举列 one-hot；类别超限显式报错 |
| calculate_metric | — | 输出每列统计量表（count/missing/nunique/mean/std/min/q25/median/q75/max） |
| outlier_detection | `--method`(zscore)、`--threshold`(zscore 3 / iqr 1.5)、`--action`(remove)、`--columns` | zscore/iqr；remove/clip/flag |
| pca | `--n_components`(2)、`--columns`、`--whiten`(false) | 输出 PC1..PCn |
| calculate_correlation | `--method`(pearson) | pearson/spearman/kendall 相关系数矩阵 |
| feature_combine | `--expressions`(必填) | `新列=A*B,新列2=C-D`（pandas eval） |
| feature_importance | `--label`(必填)、`--method`(random_forest)、`--metrics` | rf/logistic_regression/xgboost；附加 iv/mutual_info/variance |
| hadamard_multiply | — | 两输入文件数值列逐元素相乘（按位置对齐） |
| union_join_data | `--mode`(union)、`--on`、`--how`(inner) | union=concat；join=pandas merge |
| run_sql | `--sql`(必填) | 输入文件注册为 t1,t2..；sqlite 内存执行（stdlib，无新依赖） |
| sort | `--by`(必填)、`--ascending`(true)、`--na_position`(last) | — |
| index_process | `--operation`(add_index)、`--name`(index) | add_index/index_to_column/rename_index |
| objective_process | `--method`(one_hot)、`--columns`、`--n_features`(16)、`--stat`(freq)、`--label` | hash/统计编码/one-hot |
| data_tranform | `--method`(必填)、`--columns`、`--dtype`、`--func`、`--threshold`、`--window`(3)、`--degree`(2) | boxcox/binarize/dtype/function/ma/polynomial |
| data_split | `--method`(row_split)、`--delimiter`、`--columns`、`--test_size`(0.2)、`--n_components`(2) | column_split/column_select/row_split/svd；row_split 输出目录下 train.csv/test.csv |
| dimension_reduction | `--method`(pca)、`--n_components`(2)、`--columns`、`--label` | pca/chi2（chi2 需 label） |
| sample | `--method`(random)、`--n`、`--frac`、`--label`、`--random_state`(42) | random/stratified/oversample/undersample |
| standardize_normalize | `--method`(z_score)、`--columns` | z_score/min_max/max_abs |
| discretization | `--method`(equal_width)、`--n_bins`(5)、`--columns` | equal_width/equal_freq/cluster(KMeans) |

**镜像**：`FROM python:3.9`，pip 装 pandas/scikit-learn/xgboost（feature_importance 声称含 xgboost）+ aliyun pip 源；`COPY job/data-process/ /app/`，ENTRYPOINT `python3 launcher.py`（对齐 dataset 算子 Dockerfile 模式）。镜像名 `ccr.ccs.tencentyun.com/cube-studio/data-process:20261215`。

**种子更新（23 条）**：gitpath → `/job-template/job/data-process`；image_name → 上述镜像；describe 去掉「(商业版)」；command 统一规范化（修 `lunacher.py`/`python` 拼写，统一 `python3 launcher.py --process_type <type>`）；`job_template_args` 按参数表补全（此前为空 `{}`）；`help_url` 指向算子目录；加 `force_update: true`。示例数据默认值引用 `myapp/example/pipeline/feature-process/` 既有样例（sync_example 会同步到 `/mnt/{{creator}}/pipeline/example/feature-process/`，样例文件与算子语义一一对应：a_hadamard/b_hadamard、duplicate_var、str_var、time.csv 等）。

### 6.2 传统机器学习算子族（L53-1/53-2 + L59-1 单机超参 + L55-1 模型评估）

**实现形态**：新目录 `job-template/job/ml-process/`，`--algorithm` 注册表 + `--mode train/predict/evaluate/search`。

```
job-template/job/ml-process/
├── launcher.py          # CLI + 分发
├── algorithms/          # 算法注册表与实现
│   ├── __init__.py      # algorithm → (estimator 工厂, 任务类型)
│   ├── tree.py          # decision_tree/random_forest/random_forest_regression/gbdt/adaboost
│   ├── linear.py        # lr/bayesian
│   ├── neighbors.py     # knn/kmeans
│   ├── boosting.py      # lightgbm/catboost（xgb 已有独立目录，不重复实现）
│   ├── discriminant.py  # lda
│   └── timeseries.py    # ar/arima（statsmodels）
├── table_io.py          # 与 data-process 同构（两镜像独立）
├── Dockerfile / build.sh / README.md
└── tests/
```

**CLI 契约**：`--algorithm`（必填）、`--mode`(train)、`--train_data`(train 必填)、`--label`(监督学习必填)、`--features`(默认除 label 外全部)、`--test_data`(predict/evaluate 必填)、`--test_size`(0.2，0=不划分)、`--model_path`(train 输出 joblib / predict·evaluate 输入)、`--metrics_path`(train/search 输出 JSON)、`--output`(predict 输出 CSV)、`--param_grid`(search，JSON)、`--order`(arima "1,1,1")、`--lags`(ar 5)、`--random_state`(42)。指标：分类 accuracy/precision/recall/f1 + 混淆矩阵；回归 mae/rmse/r2；聚类 silhouette + inertia。

**算法集 = README L53-2 宣称集 + 种子已有项**：adaboost、bayesian、decision-tree、gbdt、knn、kmeans、lightgbm、lr、random-forest、random-forest-regression、lda、catboost、arima、ar（xgb 已有独立目录不动；svm/svd/clustering/crf/fm/hmm/mcmc/mem/mst/apriori 超出 README 宣称，留待后续阶段）。

**种子更新**（builder check Q1 裁决：不做「多键吸收合并」——`Job_Template.name` unique + `old_names` 逐条 rename 撞约束，机制上走不通）：
- 上述 14 个「悬空 + python:3.9」模板 → gitpath `/job-template/job/ml-process`、新镜像、补 args、去商业版标注、`force_update`。
- 超参搜索：新键 `hyperparameter-search`（单机 GridSearchCV，L59-1 单机半项），`job_template_old_names=['hyperparameter-search-ray']` 单条 rename（该 rename 仅在新键不存在时触发、单条不撞约束，可行）。`hyperparameter-search-nni`、`hyperparam-search-ray`、`hyperparam-search-nni`、`kmean` 四个重复键**从种子 JSON 移除**；其 DB 存量行保持现状（今天本就是坏占位行，无回归），残留行清理因 `Task.job_template_id` 外键风险进路线图数据治理项。
- `sklearn` 模板（机器学习框架组，无目录）→ 指向 ml-process（`--algorithm` 以下拉呈现）。
- `model-evaluation` 模板 → 指向 ml-process `--mode evaluate`（L55-1 模型评估半项）。
- `ray-sklearn` gitpath 修正为 `/job-template/job/ray_sklearn`（目录名不匹配，一行修复）。
- `lda`/`catboost`（种子现状：远程镜像 + GitHub 外链 gitpath + 空 command + 「（企业版）」字样）一并纳入 ml-process，标注清除同时覆盖「商业版」「企业版」两种字样。

**镜像**：`ccr.ccs.tencentyun.com/cube-studio/ml-process:20261215`，FROM python:3.9 + pandas/scikit-learn/xgboost/lightgbm/catboost/statsmodels/joblib。

### 6.3 TensorBoard 内部服务（L60-1 平台入口半项）

- `init-service.json` 新增 `tensorboard`：image `tensorflow/tensorflow:2.15.0`，command `tensorboard --logdir /mnt/{{creator}}/pipeline --bind_all`，ports `6006`，volume `kubeflow-user-workspace(pvc):/mnt`。复用内部服务部署链路（ollama/mongo-express 同模式），无需新平台代码。
- notebook 镜像的 TensorBoard 插件启用（Dockerfile-ubuntu-conda:63 被注释的安装行）**不做**：基础镜像在远程、本环境无法构建验证，违反「不可验证的改动不做」原则；进 Phase 5 镜像治理。

### 6.4 种子更新机制（force_update）

- `cli.py create_template` 增加显式 opt-in 更新：种子条目带 `"force_update": true` 时，更新既有 Job_Template 行的 describe/entrypoint/args/env/expand/images_id（及 Images 行 gitpath）；不带该标记的条目维持 add-only（保住用户手工改动，影响面最小）。
- 影响面：仅本次设计列出的种子（data-process 23、ml-process 14、dataset、hyperparameter 合并、kmean 合并、sklearn、model-evaluation、ray-sklearn）置位。
- 验证：dev 栈 `myapp init` 重跑后，断言受影响行的 entrypoint/args/images 已更新、其余模板行未变。

## 7. 档 3：LLM（chat 修复，L82-1 后端子项）

### 7.1 多模态四方法（消除运行即崩溃）

**新模块 `myapp/utils/chat_media.py`**（纯 requests，OpenAI 兼容协议，配置缺失抛 `ChatMediaNotConfigured` 带明确中文提示）：

| 函数 | 协议端点 | 说明 |
|---|---|---|
| `transcribe_audio(cfg, audio, filename)` | `POST {url}/v1/audio/transcriptions`（multipart） | 语音转文字，返回 text |
| `synthesize_speech(cfg, text)` | `POST {url}/v1/audio/speech` | 文字转音频，返回 bytes |
| `describe_image(cfg, image, prompt)` | `POST {url}/v1/chat/completions`（vision 消息格式） | 图片理解，返回 text |
| `generate_image(cfg, prompt)` | `POST {url}/v1/images/generations` | 文生图，返回 url 或 b64 |

- 配置来源：`chat.service_config` 的 `asr`/`tts`/`image_to_text`/`aigc` 子对象（各含 `url`/`headers`/`model` 等），与现有 `llm_url` 同层；`view_chat.py` 的 `service_config` tips 示例同步补文档。
- 输入 `search_audio/search_image` 支持 data URL（base64 解码）与 http(s) URL（下载）。
- view 的 `asr/tts/image_to_text/aigc` 四个方法调用上述函数，错误经 `run()` 既有 return_status 通道返回给前端明确文本——「未配置 ASR 服务，请在 service_config.asr 填写 url」取代 AttributeError。
- **纳入第二个崩溃点**（builder check Q2）：`chatgpt_dall_e`（view_chat.py:1288-1289，方法体是 `pass`，openai 分支 `llm_data.model` 含 `dall` 时调用 → 返回 None → Flask 500）用 `generate_image` 同协议实现，消除即可。
- **多模态入口**（builder check Q5）：`service_type` choices 补「图文音」（当前下拉只有 openai/aihub/召回列表，管理界面无法创建多模态对话场景；REST 层不受 choices 限制，但 UI 必须可达）。

### 7.2 ChatLog 落库 + 问答记录管理（L82-1 反馈/删除）

- 恢复 `chat()` 中被注释的 ChatLog 创建；修复 `chatlog.answer_status=answer_status,` 尾逗号 bug；存完整 answer（列 String(5000)→Text，新 Alembic 迁移 + sqlite 内存测试，对齐既有迁移测试范式）。
- **收尾全覆盖**（builder check Q2）：`chat()` 有多个提前 return 的分支（dall_e、aihub `aigc4`、流式异常、流式成功 finish）。统一经 `close_chatlog(chatlog, answer_status, err_msg, answer)` 收尾——内部用独立 session（`session_scope(nullpool=True)`，模式对齐 sqllab），任何路径退出前把行写成终态（失败分支 fail-fast 写 `answer_status='失败'` + err_msg），不允许留下悬挂的 `created` 行。
- 新视图 `ChatLog_ModelView_Api`（`/chatlog_modelview/api`）：list/show/delete + `POST /feedback/<id>` 写 `manual_feedback`；`ChatLog_Filter`（非 admin 仅本人）+ `check_edit/delete_permission`（本人或 admin，模式对齐 Dataset 视图）；home.py 智能对话分组加「问答记录」菜单。
- dev 集成验证：chat 调用（LLM 后端不可达走失败分支，属预期系统错误路径）后 ChatLog 行存在且 err_msg/status 真实；feedback 接口写入；权限过滤生效。

### 7.3 系统提示词

- `generate_prompt`：`service_config.system_prompt` 非空时，返回 `[{'role':'system',...},{'role':'user',...}]`；为空时行为不变（不改变现有对话语义）。

## 8. 验证方案（每档的可验收闭环）

| 档 | 单元测试 | 集成验证（dev 栈） |
|---|---|---|
| 数据集 | `dataset_files` 工具：路径解析/文件名清洗/后缀白名单/上限裁断/profile/preview 行结构（临时 CSV） | 起后端：curl 上传→path 校验通过；curl explore 返回真实 profile；sqllab 在 **app 上下文内同步调用** `handle_task`/`submit_task(enable_async=False)`（builder check Q4：dev 无 celery worker 且 Redis 故障，`.delay()` 路径不可达；同步调用是同一函数体，属真实调用链），mysql（.env.local 真库）执行 `select 1 limit 1` 返回结果、坏 URI 返回 failure+err_msg（假成功消除的直接证据） |
| ML/DL | data-process 23 算子、ml-process 各算法 train/predict/evaluate/search、run_sql、异常路径（缺列/未知类型/非法参数） | `python -m unittest discover`；`myapp init` 重跑断言 force_update 生效（受影响行更新、其余行不变）；JSON 种子契约测试（受影响条目 gitpath/image/args 非空且 describe 不含「商业版」与「企业版」两种标记）；docker build 尝试（联网成功则验镜像，失败则如实记档） |
| LLM | `chat_media` 四函数（本地 stdlib mock HTTP server 断言请求/响应）+ 未配置异常 | 起后端：图文音 chat 未配置 → 明确错误文本（非 500）；ChatLog 落库/查询/反馈/删除；alembic 迁移 sqlite 测试 |

- 前端：**不重建 bundle、不提交**（工作树含未提交 WIP，构建会把 WIP 编译进产物；用户未要求 commit）。验证 = `npx tsc --noEmit` 类型检查 + dev server（`npm run start` :3000 代理到后端）浏览器走查两个新页面（chrome-devtools）。bundle 重建入库延后到 WIP 提交之后，记入 MEMORY.md。
- 汇总命令进 `tests/` 或文档，全部结果如实记录（失败即失败）。

## 9. 风险与对策

| 风险 | 对策 |
|---|---|
| 镜像未推送，k8s 部署拉不到 | 记档：镜像 push 是部署动作，需要仓库凭证；种子里镜像名已定 |
| force_update 覆盖用户对模板的手工改动 | 仅本次清单置位；设计文档与提交说明写明 |
| host（py3.11/pandas2.1）与镜像（py3.9/pin 版本）库差异 | 镜像内 pin 版本（sklearn 1.5.x 兼容 py3.9）；测试只覆盖跨版本稳定 API |
| Redis MISCONF 使 chat 历史缓存失败 | 环境问题，等待运维修复；代码不做兜底（既有 try/except print 是上游遗留，不在本次扩散范围，新代码不允许） |
| 前端构建清空 `static/appbuilder/frontend`（含 distChat） | 严格走 run.sh 的构建-备份-恢复流程 |
| 老种子键名含拼写（data-tranform） | 保持键名不变（改名会产生 DB 双行），仅在 describe/args 层面修正 |
| 4 个重复模板 DB 残留行（hyperparam-search-nni 等） | 保持现状（本就是坏占位行）；删除有 `Task.job_template_id` 外键风险，进路线图数据治理 |
| 上一会话未提交 WIP | 不触碰、不提交；前端 bundle 不重建（避免把 WIP 编译进产物），验证走 tsc + dev server |

## 10. 决策记录（备选方案与取舍）

1. **范围**：三档各做一个闭环（方案 A）vs 只补 A 类 vs 全量自研 55 算子 —— 选 A（对话裁决）。
2. **特征处理实现**：单 launcher 多 process_type（沿用商业版命令契约，种子链路现成）vs 每算子独立目录（重复 23 份 Dockerfile/镜像）—— 选单 launcher。
3. **ML 算法范围**：README 宣称集 + 种子已有项 vs 全部 30 个模板（含 crf/fm/mcmc 等非宣称项）—— 选前者，非宣称项留路线图。
4. **种子更新**：放开全量 update（覆盖用户改动，影响面大）vs force_update opt-in vs 一次性 SQL 脚本（不可复现）—— 选 force_update。
5. **sqllab impala**：保留（无驱动 → 又一个假成功源）vs 移除 —— 移除；presto 补驱动真实支持。
6. **一键探索**：只读 profile vs 顺带回写 features/entries_num —— 只读（回写是另一个产品决策，避免隐式副作用）。
7. **TensorBoard**：改 notebook 镜像 Dockerfile（不可构建验证）vs 内部服务种子（复用既有服务链路，可静态验证）—— 选内部服务。
8. **chat 多模态**：实现 OpenAI 兼容真实调用 vs 仅把 AttributeError 改成报错 —— 前者（追上商业版的意图）+ 未配置时明确报错。
9. **vLLM 推理示例种子（L78-3）**：纳入 vs 缓 —— 缓（无 k8s 无法验证部署链路，纯数据种子收益低），进 Phase 3。

**Builder check 追加裁决（2026-12-15，无人值守模式下自行拍板，全部有仓库证据支撑）**

10. **种子合并（Q1）**：`old_names` 多键吸收在 unique 约束下不可行 → 放弃合并；单条 rename（`hyperparameter-search` ← `hyperparameter-search-ray`）可行；其余 4 个重复键从种子移除、DB 行留待数据治理（外键风险）。
11. **chat 崩溃点全集（Q2）**：`chatgpt_dall_e`（`pass` 方法体）与四个缺失多模态方法同级，一并纳入实现；ChatLog 所有提前 return 分支统一 `close_chatlog` 收尾（独立 session），不留悬挂 `created` 行。
12. **前端交付形态（Q3）**：用户未要求 commit + 工作树有 WIP → 本阶段不重建不提交 bundle；`tsc --noEmit` + dev server 走查验收，bundle 重建延后。
13. **sqllab 验收 harness（Q4）**：dev 无 celery worker 且 Redis 故障 → 同步调用 `handle_task` 验收（同一函数体即真实调用链），不引入同步开关之类的平台改动。
14. **多模态 UI 入口（Q5）**：`service_type` choices 补「图文音」，否则管理界面永远造不出多模态场景（REST 层不受 choices 限制但 UI 必须可达）。
15. **impala 移除的连带修复（Q6）**：`sqllab_config` 历史 URI 回填循环加已知引擎过滤——不动这处，移除 impala 会激活一个吞异常的静默降级路径。
16. **企业版字样（Q7）**：lda/catboost 描述用「（企业版）」，契约测试与标注清除同时覆盖「商业版」「企业版」。

## 决策修正（2026-12-16，用户裁决「不减功能」）

「不减功能」最终口径（用户三轮澄清）：判断对象是**功能集合**，不是条目数量。

1. 规划占位不清理：未实现的菜单/链接、无实现的函数、悬空模板（会报错）属"规划要有但未实现"，保留或补实现；禁止因报错删除。据此保留 hyperparameter-search-ray / hyperparameter-search-nni（ray/nni 分布式超参搜索，与单机搜索是不同功能）的种子占位，撤回 §6.2 对它们的合并删除。
2. 重复入口要删除：同一功能的键名拼写变体是冗余——hyperparam-search-ray / hyperparam-search-nni / kmean 已从种子删除（161 键）。§6.2 原始的"重复键移除"结论对这三键成立，对 ray/nni 两个功能键不成立。
3. 引擎占位补真执行：撤回 §5.3 的"移除 impala"，恢复注册并补 impyla 驱动做成真执行；配套 clickhouse-sqlalchemy 钉 0.2.4（0.3.x 仅支持 SQLAlchemy 2.0）、thrift 钉 0.16.0（impyla 硬钉）。
4. 既有 DB 数据的删除需用户点名确认：遗留行 hyperparam-search（无种子支撑的变体名）保留待裁决。
