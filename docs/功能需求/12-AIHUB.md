# AIHub · 目标功能需求

> 域定位：本域负责 AIHub 应用市场与开发者体系——CubeStudio SDK 与 AIHub 应用开发规范（`app.py` 契约、应用生命周期、模型加载与预训练权重下载）、应用市场目录与卡片式展示、AIHub 应用运行时（Web 体验与同步 / 异步 API 推理）、一键转 Notebook 开发、一键转 Pipeline 微调链路、一键部署 Web 与推理服务、注册 / 调用 AIHub 应用算子（`aihub-register`、`aihub-inference`）以及 Label Studio 自动化标注对接。自动学习服务主写于 `07-训练编排与任务流.md`，本册仅保留联动引用；智能对话的 AIHub 接口模式见 `09-大模型.md`。

## SDK 与开发规范

### CubeStudio SDK（平台客户端与 AIHub 应用开发框架）

- **目标行为**：
  - 提供 Python SDK 包 `cubestudio`，覆盖平台 REST 薄客户端与 AIHub 应用开发框架两类能力。
  - 平台客户端：`init(host, username, token)` 初始化全局连接并以 `/users/api/` 校验用户名与 token 匹配（不匹配抛明确错误），成功后预实例化内置资源客户端；`Client(ModelClass)` 取通用 CRUD 客户端，支持 `search`（分页过滤）、`one`、`show`、`add`、`update`、`delete`、`add_or_update`、`single_action`、`multi_action`、`upload`；列表接口以 `form_data` JSON 承载 FAB 过滤条件，响应解析对 HTTP 错误、非 JSON 响应、业务 `status != 0` 显式抛 `ApiError`。
  - 资源对象覆盖 `Project`、`Job_Template`、`Pipeline`、`Task`、`Notebook`、`InferenceService`、`TrainModel`、`Workflow`、`Images`、`Repository`、`MyUser`、`User`（各自 `path` 对应平台 `*_modelview/api` 路由）；动作封装：`Pipeline.run()`（`/run_pipeline/<id>`）、`Task.run()`（`/run/<id>`）、`Task.stop()`（`/clear/<id>`）、`Task.log(follow=...)`（经 `/log/<id>` 的 302 解析到 k8s 日志读取路径并支持持续跟踪）、`Notebook.reset(wait=True)`（`/reset/<id>`，等待 Running 后打印 JupyterLab 地址，`notebook_url` 按扩展字段 `root` 定位工作目录）、`InferenceService.deploy(stag='prod')`（`/deploy/<stag>/<id>`）与 `clear()`。
  - 数据集 SDK（`cubestudio.dataset.Dataset`）：`compress` / `decompress`（zip 打包与解包，逐项校验防路径穿越）、`encrypt` / `decrypt`（Fernet 对称密钥加解密，非法密钥或篡改密文抛错）、`upload`（调用数据集 `/upload_file/` 落个人工作目录并登记到 `path` 或 `segment[partition]`）、`download`（按数据集或分区获取下载地址并下载到本地，返回本地文件列表）。
  - AIHub 应用开发框架（`cubestudio.aihub`）：`Model` 基类与 `Field`、`Validator`、`Field_type`（text/markdown/html/image/audio/video/file/number/select/json）、`check_has_load` 装饰器（`load_model` 只执行一次）；Web 运行时（FastAPI + Gradio + Celery）由 `cubestudio.aihub.web.server` 提供（详见本册「AIHub 应用运行时」）；预训练权重下载由 `cubestudio.aihub.pretrained` 提供；容器入口脚本 `aihub/src/docker/entrypoint.sh` 在执行命令前自动设置 `APPNAME` 并加载可选 `/init.sh`。
- **入口 / 接口**：
  - 包定义：`aihub/src/setup.py`（包名 `cubestudio`；基础依赖 requests、cryptography、fastapi、uvicorn、celery、redis、numpy；可选 extra `web` = gradio，`hub` = huggingface_hub / modelscope）
  - 导入入口：`from cubestudio import init, Client, Model_Client, ApiError, Model`；`cubestudio.request.model_client`、`cubestudio.request.model`、`cubestudio.dataset.dataset`、`cubestudio.train.task`、`cubestudio.aihub.model`、`cubestudio.aihub.pretrained`、`cubestudio.aihub.web.server`、`cubestudio.aihub.web.celery_app`
  - 使用示例：`myapp/example/pipeline/sdk/`（`train.ipynb`、`pipeline.ipynb`、`notebook.ipynb`、`inference.ipynb`、`llm.ipynb`、`trainmodel.ipynb`）；数据集示例 `aihub/example/dataset-example.py`
  - 应用镜像：`aihub/deep-learning/app1/Dockerfile`（构建上下文为仓库根，`COPY aihub/src /src` 后安装 SDK）
- **验收要点**：
  - `init(host, username, token)` 对有效凭据返回成功并完成内置客户端初始化；凭据不匹配抛出「token和用户名不匹配」明确错误；未初始化调用客户端抛 `ApiError`。
  - `Client(Project).search(...)` / `one(...)`、`add_or_update(...)` 与平台 `*_modelview/api` 正常交互；HTTP >= 400 或业务 `status != 0` 抛 `ApiError` 并带错误消息。
  - `Dataset` 压缩/解压往返一致、含越界路径的压缩包被拒；加解密往返一致、密钥不匹配抛错；上传/下载与数据集接口端到端可用。
  - `Task.log(follow=True)` 持续轮询直至容器日志不再增长或超时；`Notebook.reset()` 等待 Running 后返回可访问的 JupyterLab 地址；`InferenceService.deploy()` 触发发布。
  - SDK 可在应用镜像中安装并被 `app.py` 导入（`cubestudio.aihub.model.Model` 等）。
- **依赖 / 边界**：
  - SDK 通过 `requests` 直连平台 HTTP 接口（`verify=False` 兼容自签证书），凭据来自平台用户 Authorization token。
  - 数据集加解密依赖 `cryptography`；异步推理依赖 `REDIS_URL` 与 Celery / redis 包；Gradio 界面依赖可选 extra `web`；预训练权重下载依赖可选 extra `hub`（ModelScope / huggingface_hub）。
  - SDK 只封装平台接口与 AIHub 应用框架，不包含模型权重、具体模型算法实现与平台服务端逻辑。

### AIHub 应用开发规范与生命周期

- **目标行为**：
  - AIHub 应用以「一个应用目录 + `app.py`」为标准形态：目录名必须与 `Model.name` 一致（小写字母 / 数字 / 中划线，最长 54 字符）；应用声明基础信息字段 `name`、`label`、`describe`、`field`（机器视觉 / 听觉 / 自然语言 / 多模态 / 大模型）、`scenes`、`status`、`version`、`pic`、`images`、`doc`、`source`、`type_`（`dateset,notebook,train,inference,web` 能力组合）、`hot`、`price`。
  - 应用通过 `Field` 声明训练输入 `train_inputs`、推理输入 `inference_inputs`、推理输出 `inference_outputs`、示例输入 `web_examples` 与推理资源 `inference_resource`（`resource_memory` / `resource_cpu` / `resource_gpu`）；`Field` 支持类型、中文标签、描述、默认值、候选项与校验器（必填、正则、数值范围、候选集合）；`validate_inputs` 按声明校验并补默认值，未知参数原样透传给 `inference`。
  - 应用按需实现生命周期方法：`set_dataset(**kwargs)`（示例数据集生成 / 下载）、`train(save_model_dir=None, **kwargs)`（微调训练并把模型保存到 `save_model_dir`）、`load_model(save_model_dir=None, **kwargs)`（加载模型，受 `check_has_load` 约束只执行一次）、`inference(**kwargs)`（推理，返回单条字典或字典列表）、`labelstudio_predict(...)`（自动化标注）、`rtsp_inference(img, **kwargs)`（流推理）；基类默认实现抛出 `NotImplementedError` 明确消息。
  - 统一启动入口 `model.run()` 按命令行子命令分发：`web`（默认，加载模型并启动 FastAPI + Gradio 服务，支持 `--save_model_dir`、`--host`、`--port`）、`train`、`dataset`、`inference`（加载模型执行一次推理并输出 JSON）、`info`（写出 `info.json` 生成市场卡片信息）；`train` / `dataset` 子命令按方法签名自动生成命令行参数，缺少必填参数时命令行报错；未知子命令显式报错。
  - `Model.info()` / `write_info()` 生成与平台 `init-aihub.json` 及 `/model_market/all/api/register` 同构的卡片字典：基础信息、`uuid`（`<name>-<version>`）、`dataset`、`notebook`、`train`、`pre_train_model`、`inference`（含资源、输入输出、`web_examples`）、`service`（端口 80）。
  - Web 启动时按环境变量 `AIHUB_PRETRAINED_MODEL`、`AIHUB_PRETRAINED_SOURCE`（`modelscope` / `huggingface`）、`AIHUB_PRETRAINED_DIR` 按需下载预训练权重；启动容器时由入口脚本 `aihub/src/docker/entrypoint.sh` 设置默认 `APPNAME` 并执行可选 `/init.sh` 初始化脚本；平台一键部署经 `build_app_env` 注入 `APPNAME`、`PYTHONUNBUFFERED=1`、`TZ=Asia/Shanghai` 等环境。
  - 开发规范文档说明应用目录构成（`app.py`、`Dockerfile`、`init.sh`、示例图片、可选 `README.md` / `build.sh`）、镜像构建与调试方式、开发 / 体验部署命令与 `PYTHONPATH=/src/:/github/` 约定。
- **入口 / 接口**：
  - 基类与字段：`cubestudio.aihub.model.Model`、`Field`、`Field_type`、`Validator`、`check_has_load`（`aihub/src/cubestudio/aihub/model.py`）
  - 参考应用：`aihub/deep-learning/app1/`（`app.py`、`Dockerfile`、`init.sh`、`build.sh`、`example.jpg`、`info.json`、`README.md`）
  - 规范文档与示例：`aihub/README.md`（共建形式与贡献规范）、`aihub/deep-learning/APP.md`（`app.py` 开发、`Model` 配置与启动命令）、`aihub/deep-learning/README.md`（应用目录、镜像调试与运行命令）、`aihub/deep-learning/app1/README.md`、`aihub/doc/dataset.md`（数据集格式）、`aihub/example/dataset-example.py`
  - 应用容器入口：`aihub/src/docker/entrypoint.sh`；应用镜像构建示例：`aihub/deep-learning/app1/build.sh`
  - 平台侧对应：`Aihub` 模型字段（见本册「模型市场应用卡片与分类展示」）
- **验收要点**：
  - 按规范创建的应用目录，`python app.py info` 生成 `info.json` 且字段与 `Model.info()` 描述一致；`python app.py dataset` / `train` / `inference` / `web` 分别执行对应生命周期方法。
  - 未提供 `set_dataset` / `train` / `load_model` / `inference` / `labelstudio_predict` / `rtsp_inference` 实现的调用抛出 `NotImplementedError` 明确消息；未知子命令报错。
  - 输入字段声明后，运行时对缺必填、越界、非候选集、类型不符返回明确校验错误，合法输入补默认值，未知参数透传给 `inference`。
  - `load_model` 在 `check_has_load` 保护下只执行一次；`start_web` 在配置 `AIHUB_PRETRAINED_MODEL` 时完成对应来源权重下载。
  - 参考应用 `app1` 可按文档命令完成生成数据、训练、推理与启动 Web（Web 依赖 gradio，缺失时显式报错）。
- **依赖 / 边界**：
  - 模型权重与具体模型应用代码默认不在仓库内（仅 `aihub/deep-learning/app1` 参考应用在仓内）；预训练权重按需从 ModelScope / HuggingFace Hub 下载，依赖外网可达与对应客户端库。
  - 应用镜像构建与推送依赖镜像仓库与基础镜像；`gradio` 为可选运行时依赖，缺失时启动 Web 显式报错。
  - 应用名与目录名一致性约束由 `aihub-register` 算子与平台卡片可用性判定共同校验。
  - 模型精度与推理效果不属于平台功能验收范围。

## 模型市场与卡片展示

### 模型市场应用卡片与分类展示

- **目标行为**：
  - 平台提供 AIHub 模型市场，以卡片形式展示应用目录：应用实体 `Aihub` 保存中英文名、描述、领域、场景、类型、图片、镜像、版本、热度、价格、文档地址、扩展状态，以及数据集 / 在线开发 / 任务模板 / 微调流水线 / 预训练模型 / 推理配置 / 服务化配置等 JSON 字段；卡片数据由种子 `myapp/init/init-aihub.json` 经 `flask init` 导入（按 `uuid` 新增或更新），并可通过 `/model_market/all/api/register` 按 `uuid` 新增或更新单张卡片（`upsert_aihub_card` 校验 `name` / `label` / `describe` / `uuid` 必填、`hot` / `price` 数值合法，`doc` 为相对路径时拼接 `GIT_URL` 前缀，`train` 配置写入 `job_template` 字段）。
  - 市场按 AI 领域分为 6 个菜单视图：全部应用、视觉、语音、自然语言、多模态、大模型，分别按 `field` 过滤维度返回对应卡片；列表默认按热度倒序、每页 100 条，支持按描述 / 中文名 / 英文名 / 场景 / 扩展字段搜索；列表以卡片渲染（`list_ui_type=card`、卡片宽 23%、高 250px）。
  - 卡片内容：示例图片（`pic` 为 `http(s)` 绝对地址时直接使用，否则取 `/static/aihub/deep-learning/<name>/<pic>`，加载失败回退 `/static/assets/images/aihub_loading.gif`）、中文名与描述浮层、状态边框（`status=online` 显绿色边框）、操作区按应用状态渲染：付费应用（`price > 0`）渲染为不可操作标签并提示需授权使用；未上线应用（`status != online`）提示暂不可用；付费与未上线之外且既无真实应用代码也无已部署镜像的卡片，三个操作项（开发 / 训练 / 部署web）渲染为不可用文本并说明原因；仓内存在真实应用代码（`aihub/<分类>/<name>/app.py`）或已部署（镜像可用且 `expand.status=online`）的卡片渲染真实操作链接（开发 → `/model_market/all/api/notebook/<id>`、训练 → `/model_market/all/api/train/<id>`；未部署时「部署web」→ `/model_market/all/api/service/<id>`，已部署时「卸载」→ `/model_market/all/api/service/delete/<id>` 与「体验」→ `/model_market/all/api/web/<id>`）；卡片操作区不渲染 `javascript:void(0)` 死链。
  - 应用目录规模与分类：种子目录约 520 张卡片（按机器视觉 173、自然语言 153、听觉 99、多模态 46、大模型 50 等分类组织，另含未知分类），覆盖预训练模型、数据集、在线开发、微调、推理、Web 服务等类型；只有仓内真实应用代码（如参考应用 `app1`）或已部署可用镜像的卡片开放一键操作，其余卡片如实提示不可用。
  - 顶部导航提供模型市场快捷入口（站内相对路径 `/frontend/ai_hub/model_market/model_visual`）；前端列表组件支持卡片 / 表格两种展示形态，支持列表、详情、搜索与卡片内嵌 HTML 渲染。
  - 卡片管理接口基础权限为查看与列表；可编辑字段包含 AI 领域选择（机器视觉 / 听觉 / 自然语言 / 多模态 / 大模型）。应用部署状态在资源清理时同步维护：在总资源页删除 `aihub` 命名空间对应资源后，应用 `expand.status` 置为 `offline`。
- **入口 / 接口**：
  - 菜单：AIHub > 模型市场 > 全部应用（`/model_market/all/api/`）、视觉（`/model_market/visual/api/`）、语音（`/model_market/voice/api/`）、自然语言（`/model_market/language/api/`）、多模态（`/model_market/multimodal/api/`）、大模型（`/model_market/aigc/api/`）；顶部导航按钮 `/myapp/navbar_right` 返回模型市场相对链接
  - 路由与视图：`myapp/views/view_aihub.py`（`Aihub_base`、`Aihub_Filter`、`Aihub_Api`、`Aihub_visual_Api`、`Aihub_voice_Api`、`Aihub_language_Api`、`Aihub_multimodal_Api`、`Aihub_common_Api`；各市场视图共享 `/notebook/<int:aihub_id>`、`/train/<int:aihub_id>`、`/service/<int:aihub_id>`、`/service/delete/<int:aihub_id>`、`/web/<int:aihub_id>`、`/register`）
  - 数据模型：`Aihub`（`aihub` 表：`id`、`uuid`、`status`、`doc`、`name`、`field`、`scenes`、`type`、`label`、`describe`、`source`、`pic`、`images`、`dataset`、`notebook`、`job_template`、`pipeline`、`pre_train_model`、`inference`、`service`、`version`、`hot`、`price`、`expand`）；属性 `card`、`operable`、`deployed`、`expand_dict`（`myapp/models/model_aihub.py`）
  - 卡片渲染：`myapp/utils/aihub_card.py`（`render_card_ops`）；前端卡片列表渲染 `myapp/frontend/src/pages/ADUGTemplate.tsx`（`list_ui_type=card`、`list_ui_args`、单元格 HTML 渲染）
  - 种子与命令：`myapp/init/init-aihub.json`、`myapp/cli.py`（`flask init` 装载 `add_aihub`）、`myapp/utils/aihub_actions.py`（`upsert_aihub_card`）
  - 配置：`AIHUB_CODE_DIR`（应用代码根目录，空则用仓库 `aihub/`）、`GIT_URL`（相对 `doc` 路径拼接基础）、`AIHUB_NAMESPACE='aihub'`、`MODEL_URLS` 中 `model_market_visual` / `model_market_voice` / `model_market_language`
- **验收要点**：
  - 6 个市场视图分别只返回对应 AI 领域的应用卡片，全部视图包含所有应用；按热度倒序、分页 100 条、关键字过滤命中描述 / 中英文名 / 场景。
  - 卡片渲染显示图片、中文名、描述与正确状态边框；不存在任何卡片渲染 `javascript:void(0)` 死链。
  - 付费卡片、未上线卡片与无运行时应用代码的卡片均显示不可用标签与明确原因，不呈现可点击操作；仓内真实应用（如 `app1`）渲染「开发 / 训练 / 部署web」真实链接；已部署应用渲染「卸载 / 体验」链接且链接与已注册路由一致。
  - `/model_market/all/api/register` 按 `uuid` 新增或更新卡片，缺必填字段或非法 `hot` / `price` 返回 400；`flask init` 幂等导入全部种子卡片。
  - `doc` 为相对路径时拼成 `GIT_URL` 前缀的绝对地址，已为 `http(s)` 地址时保持原值。
  - 总资源页删除 aihub 资源后，对应卡片部署状态同步为 `offline`。
- **依赖 / 边界**：
  - 卡片示例图片经 `/static/aihub/<分类>/<name>/<pic>` 提供，`myapp/static/aihub` 在部署时链接到 `aihub/` 代码根或外部挂载路径（`AIHUB_CODE_DIR`）。
  - 应用市场目录中仅仓内存在真实 `app.py` 或已配置可用镜像并部署的应用可一键操作；仅登记元数据的卡片保持不可操作并如实提示。
  - 应用本体代码与模型权重在仓库外（参考应用 `app1` 除外）；平台负责目录、卡片、分类与操作入口。
  - 应用部署状态、一键操作与运行时详见本册「一键部署 Web 与推理服务」「AIHub 应用运行时」。

### 预训练模型目录与模型加载推理

- **目标行为**：
  - 平台模型市场聚合视觉、听觉、自然语言、多模态、大模型等领域 500+ 张应用卡片，提供预训练模型目录、示例图片、文档地址、推理输入输出与资源声明，覆盖 400+ 预训练模型选型入口。
  - 模型加载与推理遵循 AIHub 应用契约：应用在 `load_model(save_model_dir=...)` 中加载预训练模型或训练产物（`check_has_load` 保证只加载一次），在 `inference(**kwargs)` 返回推理结果；推理结果可包含文本、图片、音频、视频等字段，运行时自动将应用目录内的媒体相对路径规范化为可访问的结果 URL。
  - 预训练权重获取对接成熟模型目录与下载能力：`cubestudio.aihub.pretrained.download_snapshot(model_id, source='modelscope'|'huggingface', revision=None, cache_dir=None, local_dir=None)` 调用 ModelScope / HuggingFace 官方 snapshot 下载接口；`list_models(search, limit, source='huggingface')` 封装 HuggingFace Hub 目录查询，返回模型 id、pipeline_tag 与 downloads；缺模型 id、来源不支持或缺客户端库时显式报错。
  - Web 启动时若设置 `AIHUB_PRETRAINED_MODEL`，按 `AIHUB_PRETRAINED_SOURCE`（默认 `modelscope`）与 `AIHUB_PRETRAINED_DIR` 下载预训练权重快照并记录到应用实例后再执行 `load_model`；部署时平台把应用的预训练模型路径（`pre_train_model` 中的 `path` / `model_path` 或原值）以 `MODEL_PATH` 环境变量注入容器。
  - 支持命令行离线推理：`python app.py inference --<字段> <值>` 加载模型执行一次推理并输出 JSON 结果；Web 与 API 推理见本册「AIHub 应用运行时」；一键部署见本册「一键部署 Web 与推理服务」。
- **入口 / 接口**：
  - 目录数据：`myapp/init/init-aihub.json`（按 `field` 分类，约 520 条卡片，含模型服务类卡片与 `app1` 参考应用）
  - 下载与目录查询：`aihub/src/cubestudio/aihub/pretrained.py`（`download_snapshot`、`list_models`）
  - 应用生命周期：`cubestudio.aihub.model.Model`（`load_model`、`inference`、`start_web` 读取 `AIHUB_PRETRAINED_MODEL` / `AIHUB_PRETRAINED_SOURCE` / `AIHUB_PRETRAINED_DIR` / `MODEL_PATH`；`python app.py inference`）
  - 部署环境注入：`myapp/utils/aihub_deploy.py`（`build_app_env` 注入 `MODEL_PATH`、`RESOURCE_GPU`、`RESOURCE_CPU`、`RESOURCE_MEMORY`、`REDIS_URL` 及自定义 env）
  - 模型市场视图与卡片：见本册「模型市场应用卡片与分类展示」
- **验收要点**：
  - 模型市场按领域分类展示 500+ 张卡片，字段包含名称、描述、领域、场景、类型、图片与文档地址；按热度排序与搜索可用。
  - 给定 `AIHUB_PRETRAINED_MODEL` 与来源，Web 启动自动下载权重到本地 / 缓存目录后加载模型；缺少 `modelscope` / `huggingface_hub` 库、缺少模型 id 或不支持的来源时抛出明确错误。
  - `list_models` 返回模型 id / pipeline_tag / downloads 列表；非 HuggingFace 来源显式报错。
  - 应用部署时 `MODEL_PATH` 按 `pre_train_model` 正确注入；`python app.py inference` 输出合法 JSON 推理结果。
- **依赖 / 边界**：
  - 模型权重与应用代码不在仓库内（`app1` 参考应用除外）；400+ 预训练模型的可用性依赖外部模型仓库与网络，平台提供目录、加载协议与下载对接。
  - 预训练权重下载需外网或内网镜像可达，且安装 `modelscope` / `huggingface_hub`；推理依赖 GPU / CPU 资源与应用镜像构建。
  - 模型精度与推理质量由具体模型决定，平台不内置通用模型权重。

## 应用运行时与 API 推理

### AIHub 应用运行时（Web 体验与同步 / 异步 API 推理）

- **目标行为**：
  - AIHub 应用运行时由 `Model.start_web` 启动：写 `info.json`、按需下载预训练权重、执行 `load_model` 后以 FastAPI 应用对外服务，并挂载 Gradio 界面；默认监听 `0.0.0.0:80`（`PORT` 可覆盖）；`REDIS_URL` 配置为非本地默认值（`redis://localhost:6379/0` 视为未启用）时同时拉起 Celery worker 子进程。
  - 同步推理 API：`POST /aihub/<app>/api/model/<model>/version/<ver>/`，校验应用名 / 模型名一致（不一致返回 404 明确错误）；请求体必须为 JSON 对象，按 `inference_inputs` 做类型与约束校验（校验失败 400）；首次推理懒加载模型，推理异常返回 500 并记录日志；成功返回 `{"status": 0, "result": [...], "message": "success"}`；结果中图片 / 音频 / 视频相对路径规范化为结果文件 URL `/aihub/<app>/api/result/<path>`，越出应用目录的路径判为业务错误 400；空结果报错。
  - 健康检查：`GET /health` 与 `GET /aihub/<app>/api/health/` 返回状态、模型名、版本与是否已加载。
  - 异步推理 API（需 `REDIS_URL` 配置为非本地默认值；未配置或为本地默认值 `redis://localhost:6379/0` 时返回 503 明确文案）：`POST /aihub/<app>/api/async/` 接收单条或 `tasks` 非空数组批量提交，支持 `callback_url`，逐条校验入参，返回 `task_ids`；`GET /aihub/<app>/api/async/?task_ids=a,b` 查询任务状态（`PROCESSING` / `SUCCESS` / `FAILURE`，成功带 `result`、失败带 `error`）；`DELETE /aihub/<app>/api/async/` 取消非终态任务并返回已取消 / 无法取消列表；Celery 任务完成或失败后向 `callback_url` POST 通知（`task_id`、`state`、`result` / `error`），回调失败记录错误日志但不改变任务结果；任务队列按 `APPNAME` 隔离。
  - Gradio Web 体验界面：`/gradio/aihub/<app>/` 按 `inference_inputs` 渲染输入控件（image / audio / video / file / number / select / text）、按 `inference_outputs` 渲染输出（text / markdown / html / image / audio / video）、按 `web_examples` 预置示例（点击示例填充输入演示），标题与描述取应用 `label` / `describe`；手机端与 PC 端共用同一 Web 页面。
  - 结果文件访问：`GET /aihub/<app>/api/result/<file_path>` 仅允许读取应用目录内文件（路径穿越返回 403，文件不存在 404）。
  - 部署到平台后，应用在 `aihub` 命名空间提供服务，网关路径 `/aihub/<app>` 与 `/gradio/aihub/<app>/` 转发到应用 Service；平台卡片「体验」入口跳转 `/gradio/aihub/<app>/`。
- **入口 / 接口**：
  - 运行时实现：`aihub/src/cubestudio/aihub/web/server.py`（`create_app`、`serve`、`run_model_inference`、`normalize_output`、`build_gradio_demo`、`attach_gradio`）、`aihub/src/cubestudio/aihub/web/celery_app.py`（`is_enabled`、`submit_inference`、`query_tasks`、`cancel_tasks`、`start_worker`、`inference_task`）
  - 启动：`python app.py web --save_model_dir <dir> --host 0.0.0.0 --port 80`（`Model.run()` → `start_web`）
  - 路由：`POST /aihub/{app}/api/model/{model}/version/{version}/`、`GET|POST|DELETE /aihub/{app}/api/async/`、`GET /aihub/{app}/api/health/`、`GET /health`、`GET /aihub/{app}/api/result/{file_path}`、`/gradio/aihub/{app}/`、`/labelstudio/{health,setup,predict}`
  - 环境变量：`APPNAME`（队列名）、`PORT`、`MODEL_PATH`、`REDIS_URL`（部署时由平台 `AIHUB_REDIS_URL` 注入）、`AIHUB_PUBLIC_URL`（异步结果 URL 前缀）、`AIHUB_APP_DIR`、`AIHUB_PRETRAINED_MODEL`、`AIHUB_PRETRAINED_SOURCE`、`AIHUB_PRETRAINED_DIR`
  - 平台配置：`AIHUB_REDIS_URL`、`AIHUB_ROUTE_TIMEOUT`、`AIHUB_GATEWAY`、`AIHUB_GATEWAY_HOSTS`
- **验收要点**：
  - 启动 `app.py web` 后 `/health` 返回模型与加载状态；同步推理对合法入参返回 `status=0` 与规范化结果，错误模型名 404、非法 JSON 或入参校验失败 400、推理异常 500。
  - 媒体类结果返回可访问的 `/aihub/<app>/api/result/...` URL，越权路径返回 400 / 403，不存在文件 404。
  - 未配置 `REDIS_URL` 时异步接口返回 503 明确文案；配置后批量提交返回 `task_ids`，可查询状态、取消非终态任务，回调收到 `SUCCESS` / `FAILURE` 通知。
  - `/gradio/aihub/<app>/` 可按输入字段渲染控件并以 `web_examples` 填充示例演示；缺失 gradio 时启动显式报错。
  - 平台网关部署后 `/aihub/<app>` 与 `/gradio/aihub/<app>/` 可访问应用。
- **依赖 / 边界**：
  - FastAPI / uvicorn / Celery / Redis 为运行时依赖；Gradio 为可选依赖（启动 Web 界面必需，缺失显式报错）；未配置 `REDIS_URL` 时异步推理关闭并明确提示。
  - 运行容器与镜像构建、k8s 调度与网关配置依赖平台集群环境；模型权重依赖外部下载或应用镜像内自带。
  - 手机端与 PC 端共用响应式 Web 界面；不提供独立移动 App 与固定 demo 弹窗组件，示例演示由 Gradio Examples 承载。
  - 平台智能对话调用 AIHub 应用的「接口模式」见 `09-大模型.md`；运行时 ML Backend 自动化标注见本册「Label Studio 自动化标注对接」。

## 一键开发、微调与部署

### 一键转 Notebook 开发

- **目标行为**：
  - 对提供一键操作的 AIHub 应用，平台可一键创建与当前模型环境匹配的在线开发 Notebook：解析应用所属项目组（取应用 `expand.project`，默认 `AIHUB_DEFAULT_PROJECT='public'`，须为存在且当前用户为管理员或项目组成员的 `org` 项目组，否则返回 403 / 400 / 500 明确错误）；读取应用 `notebook` 配置（镜像缺省回退应用镜像，默认挂载 `kubeflow-user-workspace(pvc):/mnt`，资源 CPU / 内存 / GPU 默认 `2` / `4G` / `0`，IDE 类型默认 `jupyter`，节点选择器默认 `cpu=true;notebook=true`，保留自定义 `env` / `working_dir` / `root`）。
  - Notebook 名称固定为 `aihub-<应用名>`（按名称幂等：已存在则更新配置，不存在则创建）；非管理员不得修改他人已创建的 Notebook（403）；创建时写入命名空间（`NOTEBOOK_NAMESPACE`，默认 `jupyter`）、镜像、`ide_type`、`working_dir`、`env`、`volume_mount`、`node_selector`、资源规格、`image_pull_policy=Always` 与扩展字段（`source=aihub`、`aihub_name=<应用名>`，可选 `root` 工作目录），并记录创建人 / 修改人。
  - Notebook 启动后在 JupyterLab 中打开应用工作目录（由扩展字段 `root` 定位 `/notebook/jupyter/<name>/lab/tree/<root>`），使用应用镜像预置的依赖环境，可直接开发 / 调试应用代码。
  - 一键开发入口：卡片「开发」链接与视图路由调用创建逻辑后重定向到平台 Notebook 列表（`MODEL_URLS['notebook']`）并提示成功；应用未配置可用镜像（空或 `xx`）时显式报错，不存在应用返回 404。
- **入口 / 接口**：
  - 路由：`<市场视图前缀>/notebook/<int:aihub_id>`（GET/POST，如 `/model_market/all/api/notebook/<id>`；`Aihub_base.aihub_notebook`）
  - 实现：`myapp/utils/aihub_actions.py`（`create_notebook`、`notebook_config`、`resolve_project`、`DEFAULT_VOLUME_MOUNT`）
  - 配置：`AIHUB_DEFAULT_PROJECT`、`NOTEBOOK_NAMESPACE`、`MODEL_URLS['notebook']`
  - 数据模型：`Aihub.notebook`（JSON 配置）、`Notebook`（`notebook` 表；扩展字段 `expand.source=aihub`、`aihub_name`、`root`）
  - 卡片入口：`myapp/utils/aihub_card.py`「开发」链接
- **验收要点**：
  - 点击卡片「开发」或访问对应路由后生成 / 更新名为 `aihub-<应用名>` 的 Notebook，镜像 / 资源 / 挂载 / 环境变量 / 节点选择器与解析后的应用配置一致，重定向到 Notebook 列表并提示成功。
  - 重复触发幂等更新同一 Notebook 而不产生重复记录；非管理员修改他人 Notebook 被拒 403；无项目组权限被拒 403；应用无可用镜像报 400；不存在应用 404。
  - Notebook 启动后 JupyterLab 定位到应用工作目录（`root`）。
- **依赖 / 边界**：
  - Notebook 实际启动与调度依赖平台 notebook 命名空间、共享存储（`volume_mount`）与集群资源；应用镜像需已构建并推送到可访问镜像仓库。
  - 「提供符合当前模型所需环境的 Jupyter」以应用配置的镜像与依赖为准；平台不内置各模型专属 notebook 镜像。

### 一键转 Pipeline 微调链路

- **目标行为**：
  - 对提供一键操作的 AIHub 应用，平台可一键生成微调任务流，链路固定为「示例数据集下载 → 模型微调训练 → 模型注册 → 部署微调后模型」：`dataset` → `train` → `model-register` → `deploy-service` 四个串行节点，任务流描述为「AIHub 一键微调：<应用中文名>」，名称为 `aihub-<应用名>-<用户名>`（按名称幂等：已存在时重建任务节点），调度类型 `once`，写入 `dag_json` 与节点布局 `expand`。
  - 为当前应用自动创建 / 更新两个专属任务模板：`aihub-<应用名>-dataset`（入口 `python app.py dataset`，参数含 `--save_dataset_dir`）与 `aihub-<应用名>-train`（入口 `python app.py train`，参数含 `--save_dataset_dir`、`--save_model_dir`、`--epochs` 及由 `train.inputs` 生成的参数 schema 与默认值）；模板归属项目组 `AIHUB_JOB_TEMPLATE_PROJECT`（默认「模型服务化」，`type=job-template`），应用镜像自动登记到 `Images`，模板扩展字段 `source=aihub`。
  - 数据集与模型目录固定位于 `/mnt/{{creator}}/aihub/<应用名>/dataset` 与 `/mnt/{{creator}}/aihub/<应用名>/model`，四个节点统一挂载 `kubeflow-user-workspace(pvc):/mnt`；模型版本以应用 `version` 为准，缺省为 `v` 加 `%Y%m%d` 时间串。
  - 模型注册节点复用平台 `AIHUB_MODEL_REGISTER_TEMPLATE`（默认 `model-register`），参数含项目组、模型名（应用名）、模型版本、模型路径、描述、框架 `aihub` 与推理框架 `serving`；部署节点复用 `AIHUB_DEPLOY_TEMPLATE`（默认 `deploy-service`），参数含项目组、`service_type=serving`、服务标签、模型名 / 版本 / 路径、应用镜像、启动命令 `python app.py web --save_model_dir $model_path`、端口 80、副本数 1、推理资源配置（取应用 `inference` 配置的 CPU / 内存 / GPU）与挂载。
  - 任务资源配置：训练节点取 `train` 配置的 CPU / 内存 / GPU（默认 `2` / `4G` / `0`），超时 3600 秒；数据集与注册 / 部署节点为 2 CPU / 2G。
  - 入口：卡片「训练」链接与视图路由创建流水线后重定向到任务流编排页（`/pipeline_modelview/api/web/<pipeline_id>`）并提示成功；缺少必需模板、应用无可用镜像、无项目组权限、`train.inputs` 参数缺少名称时显式报错（403 / 400 / 500），不存在应用 404。
  - 微调完成后模型注册为平台模型，并由部署节点作为推理服务发布，实现「支持微调后模型部署」。
- **入口 / 接口**：
  - 路由：`<市场视图前缀>/train/<int:aihub_id>`（GET/POST，如 `/model_market/all/api/train/<id>`；`Aihub_base.aihub_train`）
  - 实现：`myapp/utils/aihub_actions.py`（`create_train_pipeline`、`ensure_app_job_template`、`_train_inputs_schema`、`_get_or_create_job_template_project`、`_get_or_create_images`、`_require_job_template`、`DEFAULT_VOLUME_MOUNT`）
  - 任务模板（种子 `myapp/init/init-job-template.json`）：`model-register`、`deploy-service`；配置 `AIHUB_JOB_TEMPLATE_PROJECT`、`AIHUB_MODEL_REGISTER_TEMPLATE`、`AIHUB_DEPLOY_TEMPLATE`、`PIPELINE_NAMESPACE`
  - 应用配置字段：`Aihub.job_template`（训练配置：`inputs`、`args`、`resource_cpu` / `resource_memory` / `resource_gpu`）、`Aihub.inference`（部署资源配置）、`Aihub.version`、`Aihub.images`
  - 卡片入口：`myapp/utils/aihub_card.py`「训练」链接
- **验收要点**：
  - 触发一键微调后生成含四个节点与正确上下游依赖的 `Pipeline` 与 `Task`，名称与描述正确；重定向到任务流编辑页。
  - 生成的两个应用专属模板入口、参数 schema、镜像与项目组正确；若 `model-register` / `deploy-service` 模板缺失则显式报错。
  - 各节点参数满足：数据集目录与模型目录约定、模型注册框架 `aihub`、部署节点启动命令与端口 80、推理资源配置来自应用 `inference` 配置。
  - 重复触发幂等更新同一流水线（不重复创建），权限不足 403，应用无可用镜像或目录不可用 400 / 500。
  - 流水线运行后依次产出数据集、模型文件、注册模型与推理服务部署。
- **依赖 / 边界**：
  - 依赖种子中的 `model-register`、`deploy-service` 任务模板与平台任务流、模型管理、推理服务链路；应用专属模板与镜像记录在首次一键微调时自动创建。
  - 应用镜像、`app.py` 的 `dataset` / `train` 方法实现、共享存储挂载与集群 GPU / CPU 资源为运行前提；微调效果与训练时长不属于平台功能验收范围。
  - 自动学习（表格场景）链路见 `07-训练编排与任务流.md`「自动学习服务」；本链路面向 AIHub 应用场景。

### 一键部署 Web 与推理服务

- **目标行为**：
  - 对提供一键操作的 AIHub 应用，平台可在 `aihub` 命名空间一键部署为 Web + API 服务：校验应用名符合 k8s 命名规范（小写字母 / 数字 / 中划线，最长 54）且配置了可用镜像（空或 `xx` 显式报错）；在默认集群 `CLUSTERS[ENVIRONMENT]` 中创建 Deployment（启动命令 `bash -c 'python app.py web'`，端口 80，标签 `app=<应用名>`、`user=<用户名>`、`pod-type=aihub`，资源 CPU / 内存 / GPU 取应用 `inference` 配置默认 `2` / `4G` / `0`，镜像拉取策略 `IMAGE_PULL_POLICY`、拉取密钥 `HUBSECRET`、`HOSTALIASES`，挂载默认 `kubeflow-user-workspace(pvc):/mnt`，节点选择器与工作目录取应用配置，环境变量由 `build_app_env` 注入 `APPNAME`、`PYTHONUNBUFFERED`、`TZ=Asia/Shanghai`、`RESOURCE_GPU` / `RESOURCE_CPU` / `RESOURCE_MEMORY`、`MODEL_PATH`、`REDIS_URL` 与自定义 env）、Service（端口 80，不启用负载均衡器）、按域名的 Istio 入口（主机 `<应用名>.<SERVICE_DOMAIN>`）以及路径前缀 VirtualService（网关 `AIHUB_GATEWAY` 默认 `kubeflow/kubeflow-gateway`，主机 `AIHUB_GATEWAY_HOSTS` 默认 `*`，前缀 `/aihub/<应用名>` 与 `/gradio/aihub/<应用名>/`，路由超时 `AIHUB_ROUTE_TIMEOUT` 默认 `3000s`）。
  - 部署成功后应用扩展字段 `expand.status='online'`、`expand.deploy_host=<域名>`，卡片切换为「卸载 / 体验」操作；解除部署删除 Deployment、Service、域名入口与路径 VirtualService 并把 `expand.status` 置为 `offline`。
  - 体验入口：已部署应用访问 `<市场视图前缀>/web/<id>` 重定向到网关路径 `/gradio/aihub/<应用名>/`；未部署但有文档地址时跳转文档页；未部署且无文档地址时显式报错；部署 / 卸载完成后重定向到该命名空间的 Pod 检索页 `/k8s/web/search/<cluster>/<namespace>/<应用名>`。
  - 权限与错误语义：部署 / 卸载须当前用户对应用所属项目组有权限（管理员或项目组成员，否则 403）；应用不存在 404；镜像未配置或应用名非法 400；集群配置缺失或 k8s 调用失败显式上抛（500）。
  - 支持将 AIHub 应用（或微调后模型）部署为平台推理服务：一键微调链路末节点 `deploy-service` 通过平台推理服务链路创建 `InferenceService` 并发布 `prod`；SDK `InferenceService` 支持注册、`deploy` 与 `clear`，可将 `model_path` 指向 AIHub 应用模型目录；平台推理服务网关可转发应用运行时同步推理与 Gradio 页面。
  - 平台侧资源清理联动：在总资源页删除 `aihub` 命名空间资源时同步删除应用 Deployment / Service / 域名入口，并将对应 `Aihub.expand.status` 置为 `offline`。
- **入口 / 接口**：
  - 路由：`<市场视图前缀>/service/<int:aihub_id>`（部署）、`<市场视图前缀>/service/delete/<int:aihub_id>`（卸载）、`<市场视图前缀>/web/<int:aihub_id>`（体验）；如 `/model_market/all/api/service/<id>`
  - 实现：`myapp/utils/aihub_actions.py`（`deploy_web`、`uninstall_web`、`web_url`、`pod_search_url`、`resolve_project`）、`myapp/utils/aihub_deploy.py`（`deploy_aihub`、`uninstall_aihub`、`build_app_env`、`create_path_virtualservice`、`validate_app_name`、`deploy_namespace`、`default_cluster`）
  - 配置：`AIHUB_NAMESPACE='aihub'`、`AIHUB_DEFAULT_PROJECT`、`AIHUB_GATEWAY`、`AIHUB_GATEWAY_HOSTS`、`AIHUB_ROUTE_TIMEOUT`、`AIHUB_REDIS_URL`、`IMAGE_PULL_POLICY`、`HUBSECRET`、`HOSTALIASES`、`SERVICE_DOMAIN`、`CLUSTERS`、`ENVIRONMENT`
  - 推理服务部署：`job-template/job/deploy-service/launcher.py`（调用 `/inferenceservice_modelview/api/` 创建并 `/deploy/prod/<id>` 发布）、SDK `InferenceService.deploy()` / `clear()`（`cubestudio/train/task.py`）、示例 `myapp/example/pipeline/sdk/inference.ipynb`
  - 资源清理联动：`myapp/views/view_total_resource.py`（`aihub` 命名空间资源删除逻辑）
- **验收要点**：
  - 一键部署后集群出现对应 Deployment（1 副本、端口 80、环境变量齐备、资源与镜像正确）、Service 与域名 / 路径入口；`expand.status` 为 `online` 且记录 `deploy_host`；卡片出现「卸载 / 体验」。
  - 已部署应用访问 `/web/<id>` 跳转 `/gradio/aihub/<应用名>/`，页面与同步推理 API 可访问；卸载后资源删除且 `expand.status` 为 `offline`。
  - 应用名非法、镜像为 `xx`、缺失集群配置或 k8s 失败显式报错且不误标状态；无项目组权限 403、应用不存在 404。
  - 一键微调流水线末节点可将应用部署为推理服务（`service_type=serving`）并发布；SDK `InferenceService` 可完成注册 / 部署 / 清理。
  - 总资源页删除 aihub 资源后应用部署状态同步为 `offline`。
- **依赖 / 边界**：
  - 依赖 Kubernetes 集群、Istio 网关（`AIHUB_GATEWAY` 等配置）、镜像仓库与拉取密钥、共享存储 PVC；无默认集群配置时显式报错。
  - 手机端与 PC 端共用 Gradio 响应式 Web 页面与 API；不提供独立移动端应用与固定 demo 弹窗组件，示例演示由运行时 `web_examples` 驱动。
  - 应用镜像需已构建推送且 `app.py` 可执行 `web` 子命令；模型权重、GPU 资源与真实推理结果依赖外部环境与模型。
  - 一键部署以 Deployment / Service / 网关为运行形态；推理服务（`InferenceService`）的完整特性（弹性伸缩、分流、滚动升级、JWT 等）见 `10-模型管理与推理服务.md`。

## 市场与平台算子联动

### aihub-register：代码目录注册为市场应用

- **目标行为**：
  - 平台提供任务模板 `aihub-register`（入口 `python3 launcher.py`，镜像 `ccr.ccs.tencentyun.com/cube-studio/aihub:20270101`，项目组「模型服务化」），将应用代码目录注册为 AIHub 市场应用。
  - 流程：校验 `--code_dir` 存在且包含 `app.py` 与 `info.json`（缺失时提示先执行 `python app.py info`）；读取 `info.json` 并用 CLI 参数覆盖同名字段；校验应用名与代码目录名一致且符合 `^[a-z0-9][a-z0-9-]{0,53}$`；`uuid` 缺省为 `<name>-<version>`；校验必填字段 `name`、`version`、`label`、`describe`、`field`、`scenes`、`pic`、`images`；把代码目录复制到 `<dest_dir>/<category>/<name>`（`category` 默认 `deep-learning`，`dest_dir` 取参数或环境变量 `AIHUB_CODE_DIR`，源与目标相同则跳过，留空则不复制）；最后 POST `<HOST>/model_market/all/api/register`（Header `Authorization: SECRET`）写入平台 `aihub` 表，成功输出注册结果，失败以非 0 退出并输出明确错误信息。
  - 模板参数：必填 `--code_dir`（默认 `/mnt/{{creator}}/aihub/app1`）；可选 `--dest_dir`（默认 `/data/k8s/kubeflow/global/cube-studio/aihub`）、`--category`；应用信息覆盖参数 `--name`、`--version`、`--label`、`--describe`、`--field`（候选：机器视觉 / 听觉 / 自然语言 / 多模态 / 大模型）、`--scenes`、`--pic`、`--images`、`--doc`、`--hot`、`--price`、`--source`。
  - 平台侧 `/model_market/all/api/register` 与 `flask init` 共享唯一写入口 `upsert_aihub_card`（按 `uuid` 新增或更新，必填校验与 `doc` 地址拼接）；注册后代码位于平台应用代码根（`AIHUB_CODE_DIR`）的应用卡片即可判定为可一键操作。
  - 环境变量：`HOST`（默认 `KFJ_MODEL_REPO_API_URL` 或 `http://kubeflow-dashboard.infra`）、`SECRET`（用户 token，默认 `KFJ_CREATOR` 或 `admin`）。
- **入口 / 接口**：
  - 任务模板：`aihub-register`（种子 `myapp/init/init-job-template.json`，`gitpath=/job-template/job/aihub`，命令 `python3 launcher.py`，挂载 `/data/k8s/kubeflow/global/cube-studio(hostpath):/data/k8s/kubeflow/global/cube-studio`）
  - 实现：`job-template/job/aihub/launcher.py`（`load_card`、`copy_code_dir`、`register`、`main`）、`job-template/job/aihub/Dockerfile`、`job-template/job/aihub/build.sh`、`job-template/job/aihub/README.md`
  - 平台接口：`POST /model_market/all/api/register`（`myapp/views/view_aihub.py`、`myapp/utils/aihub_actions.py::upsert_aihub_card`）
  - 卡片可用性判定：`myapp/models/model_aihub.py`（`aihub_app_file`、`Aihub.operable`、`AIHUB_CODE_DIR`）
- **验收要点**：
  - 合法应用目录注册成功：平台 `aihub` 表新增 / 更新对应卡片，返回 `id` / `uuid` / `name`；代码复制到目标分类目录。
  - 缺少 `app.py` 或 `info.json`、目录名与 `name` 不一致、名称非法或缺少必填字段时以非 0 退出并给出明确原因；平台返回 HTTP 错误或业务失败时同样非 0 退出。
  - 相同 `uuid` 重复注册幂等更新卡片；注册后卡片按仓库代码存在性开放一键操作。
  - `--dest_dir` 为空时不复制代码仍可注册；`--doc` 为相对路径时由平台拼接 `GIT_URL`。
- **依赖 / 边界**：
  - 依赖任务模板挂载共享存储（`/data/k8s/kubeflow/global/cube-studio`）供代码复制到应用代码根，以及平台地址与有效用户 token 环境变量。
  - 算子镜像 `aihub:20270101` 需构建推送；应用镜像本身需另行构建推送，不属于注册算子职责。
  - 注册只处理元数据与代码目录，不校验应用运行效果。

### aihub-inference：调用 AIHub 应用做批处理

- **目标行为**：
  - 平台提供任务模板 `aihub-inference`（入口 `python3 client.py`，镜像 `ccr.ccs.tencentyun.com/cube-studio/aihub:20270101`，项目组「模型服务化」），批量调用已部署 AIHub 应用的同步推理接口做数据处理并写回结果文件。
  - 输入输出：输入文件支持 CSV（首行表头，按列名）与 JSONL（逐行 JSON 对象）；输出文件后缀 `.jsonl` 写 JSONL，其余写 CSV（保留原列并追加输出列，值为推理 `result` 的 JSON 字符串）。
  - 调用逻辑：由 `--aihub_name`、可选 `--aihub_version`（默认 `latest`）、`--host`（显式地址前缀）、`--namespace`（默认 `aihub`）、`--port`（默认 80）构造同步推理地址，默认 `http://<name>.<namespace>:<port>/aihub/<name>/api/model/<name>/version/<ver>/`，显式 `--host` 时为 `<host>/aihub/<name>/api/model/<name>/version/<ver>/`；`--input_column` 指定某列 JSON 字符串作为推理入参，留空则整行记录作为入参；`--output_column` 默认 `result`；逐条调用并打印进度。
  - 错误语义：输入无数据报错；HTTP 非 200、响应非 JSON 或业务 `status != 0` 时立即报错并以非 0 退出（指出第几条记录失败，不静默跳过）。
- **入口 / 接口**：
  - 任务模板：`aihub-inference`（种子 `myapp/init/init-job-template.json`，`gitpath=/job-template/job/aihub`，命令 `python3 client.py`）
  - 实现：`job-template/job/aihub/client.py`（`inference_url`、`read_records`、`write_records`、`call_record`、`run`、`main`）、`job-template/job/aihub/README.md`
  - 被调用接口：AIHub 运行时同步推理 `POST /aihub/<name>/api/model/<name>/version/<ver>/`（见本册「AIHub 应用运行时」）
- **验收要点**：
  - 对已部署且支持同步推理的应用，CSV 输入与 JSONL 输入分别正确处理并生成含 `result` 列的 CSV 或 JSONL 输出；`--input_column` 指定 JSON 入参列时按该列解析。
  - 默认集群内地址与显式 `--host` 两种调用地址均可工作，版本缺省使用 `latest`。
  - 某条记录推理失败时立即报错并以非 0 退出，不产生静默成功；空输入报错。
- **依赖 / 边界**：
  - 目标 AIHub 应用必须已部署且同步推理接口可达（集群内 DNS 或通过 `--host` 指定网关地址）；算子运行在可访问目标服务的网络环境。
  - 算子只做批量数据处理调用，不负责部署应用或模型加载；流式 / 异步推理场景使用运行时异步 API。
  - 算子镜像 `aihub:20270101` 需构建推送。

### Label Studio 自动化标注对接

- **目标行为**：
  - AIHub 应用运行时内置 Label Studio ML Backend 协议端点，应用可通过 `Model` 基类实现自动化标注能力：`labelstudio_health(**kwargs)`（默认返回空对象）、`labelstudio_setup(**kwargs)`（保存 `access_token`、`hostname`、`project` 等配置到 `labelstudio_config` 并返回握手响应）、`labelstudio_predict(tasks, project=None, label_config=None, force_reload=False, try_fetch=True, params=None, model_version=None, **kwargs)`（基类默认抛 `NotImplementedError`）。
  - 运行时对外暴露 `GET|POST /labelstudio/health`、`POST /labelstudio/setup`、`POST /labelstudio/predict`：请求体必须为 JSON 对象（否则 400）；应用未提供 `labelstudio_predict` 实现时返回 501 明确错误；执行异常返回 500 并记录日志；`setup` / `predict` 在线程池中执行避免阻塞事件循环。
  - 应用实现 `labelstudio_predict` 时按 `label_config` 解析标签约束（如 `Choice` 候选集）并返回 Label Studio ML Backend 结构：`{"results": [{"result": [...], "score": ..., "model_version": ...}], "model_version": ...}`；预测结果不在候选标签集合内时过滤或返回空结果。
  - 应用经 AIHub 一键部署上线（`expand.status=online`）后，作为 Label Studio ML Backend 接入标注项目，实现预测结果回流标注平台；视觉大模型、图像分类、语音、文本等 AIHub 应用均以同一协议接入。
  - 参考应用 `app1` 实现 `labelstudio_predict`（解析 `Choice` 候选标签并返回 `choices` 预测）；`job-template/job/yolov8/labelstudio.py` 与 `job-template/job/yolov8/server.py` 的 `/labelstudio/{predict,setup,health}` 提供模型服务模板侧的 ML Backend 实现参考。
- **入口 / 接口**：
  - 运行时端点与基类：`aihub/src/cubestudio/aihub/web/server.py`（`/labelstudio/health`、`/labelstudio/setup`、`/labelstudio/predict`）、`aihub/src/cubestudio/aihub/model.py`（`labelstudio_health`、`labelstudio_setup`、`labelstudio_predict`、`labelstudio_config`）
  - 参考实现：`aihub/deep-learning/app1/app.py`（`labelstudio_predict`）；`job-template/job/yolov8/labelstudio.py`、`job-template/job/yolov8/server.py`
  - 部署：本册「一键部署 Web 与推理服务」（`myapp/utils/aihub_actions.py::deploy_web`、`myapp/utils/aihub_deploy.py`）
  - 跨域：标注平台本体（Label Studio）接入、平台侧标注项目管理、ML Backend 代理（`/proxy/labelstudio/...`）、标注数据导入导出算子见 `05-数据标注.md`
- **验收要点**：
  - 部署后的 AIHub 应用 `/labelstudio/health`、`/labelstudio/setup`、`/labelstudio/predict` 均可访问并符合 ML Backend 协议；未提供 `labelstudio_predict` 实现的应用调用 predict 返回 501 明确错误。
  - 参考应用 `app1` 对给定标注任务与 `label_config` 返回合法 `choices` 预测，超出候选标签的预测被过滤或返回空结果。
  - 应用在 Label Studio 注册为 ML Backend 后，health / setup 握手成功、predict 返回可导入的标注预测；应用经一键部署可提供 ML Backend 访问地址。
- **依赖 / 边界**：
  - 依赖外部 Label Studio 实例与标注平台侧接入配置；Label Studio 本体不在仓库内，其部署、纳管与平台侧标注管理见 `05-数据标注.md`。
  - 自动化标注的具体模型能力与权重由各 AIHub 应用实现；平台提供 ML Backend 协议运行时、基类与部署链路，不内置各场景模型权重。
  - 应用未提供 `labelstudio_predict` 实现时明确报错（501），不静默降级。

## 范围边界与依赖前提

- **多 Python / CUDA 基础镜像**：构建配方、按需构建档与镜像标签清单见 `06-在线开发.md`「镜像族与构建配方目录」与 `02-算力调度.md`「ARM 多架构支持」；平台默认使用 `myapp/config.py` 的 `USER_IMAGE`（`ubuntu-gpu` 系列）与 `install/kubernetes/all_image.py` 中的镜像清单。
- **外部依赖前提**：
  - AIHub 应用运行时（FastAPI / Gradio / Celery / Redis）与算子镜像（`ccr.ccs.tencentyun.com/cube-studio/aihub:20270101`、应用镜像 `aihub:app1`）的构建与推送依赖镜像仓库与联网安装依赖。
  - 一键部署与推理服务依赖 Kubernetes 集群、Istio 网关与网关主机配置、共享存储 PVC、GPU / CPU 资源。
  - 预训练模型下载依赖 ModelScope / HuggingFace Hub 可达与客户端库；Label Studio 自动化标注依赖外部 Label Studio 实例；真实模型推理依赖模型权重。
  - 应用市场目录中，除参考应用 `app1` 外，应用代码与模型权重位于仓库外（由应用代码根 / `static/aihub` 挂载或外部应用集提供）；仅登记元数据的卡片保持不可操作并如实提示。
- **自动学习**：自动学习服务（场景选择、训练数据上传、FLAML 自动训练与自动部署）主写于 `07-训练编排与任务流.md`「自动学习服务」；本册仅保留 AIHub 应用一键微调链路与自动学习共用模型注册 / 部署链路的引用，不设独立需求条目。
- **非平台功能与范围外**：
  - 不提供独立手机端 App：手机端与 PC 端共用响应式 Gradio Web 界面与 HTTP API。
  - 不提供固定 demo 弹窗预览组件：示例演示由运行时根据应用 `web_examples` 渲染的 Gradio Examples 承载。
  - 卡片授权控制：平台对 `price > 0` 卡片渲染付费授权提示且不开放操作；完整计量计费与配额见 `02-算力调度.md`，不在本册展开。
  - 智能对话的 AIHub 接口模式（`/chat_modelview/api` 的 `service_type=aihub`）见 `09-大模型.md`；标注平台本体与平台侧标注管理见 `05-数据标注.md`；推理服务完整特性见 `10-模型管理与推理服务.md`；Notebook 完整能力见 `06-在线开发.md`；任务流编排与调度见 `07-训练编排与任务流.md`；用户权限与项目组见 `01-用户权限.md`。
- **跨域引用**：用户 / 项目组权限与操作日志见 `01-用户权限.md`；GPU 模式与资源配额、计量计费见 `02-算力调度.md`；访问方式与对象存储 / 元数据库见 `03-基础能力.md`；数据集与模型权重存储见 `04-数据管理.md`；Label Studio 标注平台对接见 `05-数据标注.md`；在线开发 Notebook 与镜像见 `06-在线开发.md`；任务流编排、算子模板与自动学习见 `07-训练编排与任务流.md`、`08-小模型训练与算子库.md`、`09-大模型.md`；模型管理与推理服务见 `10-模型管理与推理服务.md`；监控告警见 `11-监控与运维.md`；大模型推理、对话与知识库见 `09-大模型.md`；非功能性要求与选型偏好见 `13-非功能性需求与选型偏好.md`。
