# AIHUB 逆向需求（3 条）

> 静态核查，基于当前 working tree（3186fdd），已手工重核。
> 未触碰行未做全量复核，引用行号以当前工作树为准。

### L68-1 🟡 部分实现

- **条目**：提供开发多个python cuda版本的基础镜像
- **行为**：按“提供多组 Python/CUDA 版本组合的 GPU 开发基础镜像（构建配方 + 镜像标签）”的口径，核查仓库内可静态核对的构建链。；仓库提供参数化构建配方：cuda/python/Dockerfile 以 ARG PYTHON_VERSION 在 CUDA 基础层上安装 Python；ubuntu-gpu/build.sh 构建 cuda12.6.3-cudnn9(+python3.9) 多架构镜像；jupyter-notebook/build.sh 构建 cuda11.8/cuda12.1 的 python3.9 notebook 镜像；images/README.md 列出 cuda12.1/11.8/11.0.3/10.2/10.1/10.0/9.1/9.0 × python3.6-3.11 的镜像标签；all_image.py 与 config.py 消费 cuda12.6-cudnn9-python3.9。判 partial：当前脚本只实际组合 python3.9，历史多版本组合仅文档标签，成品镜像在外部 registry 不可静态核实。
- **实现链路**：
  - `images/ubuntu-gpu/cuda/python/Dockerfile:4` — ARG PYTHON_VERSION
  - `images/ubuntu-gpu/build.sh:6` — base_image=nvidia/cuda:12.6.3-cudnn-devel-ubuntu22.04
  - `images/ubuntu-gpu/build.sh:23` — --build-arg PYTHON_VERSION=python3.9
  - `images/jupyter-notebook/build.sh:10` — base_image=nvidia/cuda:11.8.0-cudnn8-devel-ubuntu20.04
  - `images/jupyter-notebook/build.sh:14` — base_image=nvidia/cuda:12.1.0-cudnn8-devel-ubuntu20.04
  - `images/README.md:53` — ### cuda12.1.0-cudnn8
  - `images/README.md:58` — ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda12.1.0-cudnn8-python3.11-amd64
  - `install/kubernetes/all_image.py:118` — 'ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu:cuda12.6-cudnn9-python3.9',
  - `myapp/config.py:687` — USER_IMAGE = 'ccr.ccs.tencentyun.com/cube-studio/ubuntu-gpu
- **缺失子项**：
  - 仓库当前构建脚本实际只组合 python3.9：ubuntu-gpu/build.sh 构建 cuda12.6.3-cudnn9-python3.9，jupyter-notebook/build.sh 以 PYTHONVERSION=3.9 构建 cu118/cu121 notebook；python3.6/3.7/3.8/3.10/3.11 与 cuda9/10.x/11.0 组合仅见于 images/README.md 文档标签，无对应构建脚本
  - 构建后基础镜像位于外部镜像仓库（ccr.ccs.tencentyun.com），镜像实际内容与可用性无法静态核实

### L72-1 🟡 部分实现

- **条目**：支持一键转pipeline微调链路，包括示例数据集下载，微调，模型注册，模型部署，支持微调后模型部署
- **行为**：按 AIHub 应用一键转 Pipeline 微调链路（示例数据下载→微调→模型注册→模型部署）的口径，核查链路实现与 AIHub 配置消费。；平台侧具备微调链路积木：数据集下载模板（dataset/launcher.py:135 支持 huggingface/modelscope）、训练模板（job-template/job/yolov8/train.py）、模型注册（model_register/launcher.py:71）、模型部署（deploy-service/launcher.py:18），并有示例流水线 electric-bicycle（init-pipeline.json:566，下载→标注转数据→训练→部署）与 yolov8 示例。但“一键转 pipeline”缺失：卡片“训练”为 javascript:void(0)（model_aihub.py:57）；Aihub.pipeline 无读写代码，Aihub.job_template 仅 cli.py:650 写入无消费；502 条中仅 12 条有 train 配置、0 条 pipeline 配置；electric-bicycle 链路也无模型注册节点。判 partial。
- **实现链路**：
  - `myapp/models/model_aihub.py:36` — job_template = Column(Text
  - `myapp/models/model_aihub.py:37` — pipeline = Column(Text
  - `myapp/models/model_aihub.py:57` — href="javascript:void(0)"&gt;训练&lt;/a&gt;
  - `myapp/cli.py:650` — aihub.job_template = json.dumps(
  - `myapp/example/pipeline/yolov8/aihub/app.py:37` — # 和train函数的输入参数对应，并且会对接显示到pipeline的模板参数中
  - `myapp/example/pipeline/yolov8/aihub/app.py:38` — train_inputs = [
  - `myapp/init/init-aihub.json:48` — "train": {
  - `myapp/init/init-aihub.json:49` — "resource_gpu": "2"
  - `job-template/job/dataset/launcher.py:135` — elif args.src_type=='huggingface':
  - `job-template/job/model_register/launcher.py:71` — 'framework': kwargs['framework'],
  - `job-template/job/deploy-service/launcher.py:18` — def deploy(**kwargs):
  - `myapp/init/init-pipeline.json:569` — "describe": "示例：电瓶车全流程(自动化标注-微调-部署)",
  - `myapp/init/init-pipeline.json:675` — "name": "labelstudio-train",
  - `myapp/init/init-pipeline.json:688` — "job_templete": "yolov8",
  - `myapp/init/init-pipeline.json:706` — "job_templete": "deploy-service",
  - `myapp/init/init-pipeline.json:738` — "name": "download-model",
- **缺失子项**：
  - AIHub 应用一键转 pipeline：卡片“训练”为 javascript:void(0)（model_aihub.py:57）；Aihub.pipeline 字段无任何读写代码，Aihub.job_template 仅 cli.py:650 写入、无消费方
  - init-aihub.json 502 条中仅 12 条有 train 配置（多为 resource_gpu），0 条有 pipeline 配置，无法据此生成含“示例数据下载→微调→模型注册→模型部署”的链路
  - 示例 pipeline（init-pipeline.json:566 electric-bicycle、:2 yolov8）为种子注册且 electric-bicycle 链路无模型注册节点，并非由 AIHub 应用一键生成
- **标记**：init-aihub.json 502 条中 474 条 price=1（商业版占位）；model_aihub.py:60-62 对 price&gt;0 渲染“商业版”；view_aihub.py:83 提示仅商业版可用

### L73-1 🟡 部分实现

- **条目**：提供模型一键部署提供手机端和pc端web界面和api，和demo示例弹窗演示，支持部署成推理服务
- **行为**：按模型一键部署为手机/PC web + API + demo 演示并成为推理服务的口径，核查部署链路与前端能力。；已实现：部署为推理服务（deploy-service/launcher.py:18 调用 /inferenceservice_modelview/api 创建并 deploy/prod 发布；init-pipeline.json:57 的 deploy-yolov8-web-service 节点）、web+API 服务模板（yolov8/server.py:168 gradio Blocks、:365 /v1/models/.../predict、:484 挂载 /gradio、:188 示例）、AIHub 模型经 InferenceService 部署的 SDK 示例（inference.ipynb:101 model_path 指向 aihub 应用模型目录）。缺失：AIHub 卡片“部署web”为死链（model_aihub.py:58），无 AIHub→部署创建/跳转逻辑；Aihub.inference/service 字段无消费；手机端/PC 端双端 web 与 demo 弹窗演示无仓库内实现/证据（仅外部 AIHub 应用运行时）。判 partial。
- **实现链路**：
  - `job-template/job/deploy-service/launcher.py:18` — def deploy(**kwargs):
  - `job-template/job/deploy-service/launcher.py:118` — "/inferenceservice_modelview/api/deploy/prod/%s"
  - `job-template/job/yolov8/server.py:168` — with gr.Blocks(title=label,theme=gr.themes.Default(text_size='lg')) as demo:
  - `job-template/job/yolov8/server.py:188` — gr.Examples(
  - `job-template/job/yolov8/server.py:365` — @app.post(f'/v1/models/{model_name}/versions/{model_version}/predict')
  - `job-template/job/yolov8/server.py:484` — app = gr.mount_gradio_app(app, demo, path="/gradio")
  - `myapp/example/pipeline/yolov8/aihub/app.py:57` — web_examples=[
  - `myapp/example/pipeline/yolov8/aihub/app.py:213` — def inference(self,image,**kwargs):
  - `myapp/init/init-pipeline.json:57` — "job_templete": "deploy-service",
  - `myapp/init/init-pipeline.json:60` — "label": "部署模型web服务",
  - `myapp/example/pipeline/sdk/inference.ipynb:101` — /mnt/admin/cube-studio/aihub/deep-learning/cv-tinynas-object-detection-damoyolo
  - `myapp/models/model_aihub.py:58` — href='javascript:void(0)'&gt;部署web&lt;/a&gt;
- **缺失子项**：
  - AIHub 卡片“部署web”按钮为 javascript:void(0)（model_aihub.py:58），无 AIHub→部署服务创建/跳转逻辑；Aihub.inference/service 字段仅写入无消费
  - 手机端/PC 端双端 web 界面与 demo 示例弹窗演示无仓库内实现/证据（仅外部 AIHub 应用 web 运行时；gradio 示例为静态 Examples，非弹窗）
  - AIHub 应用 web 前端的部署入口/网关配置未在仓库中出现（无 /gradio/aihub 路由生成代码；仅 SDK notebook 记录过一次手工 host）
- **标记**：init-aihub.json 502 条中 474 条 price=1（商业版占位）；model_aihub.py:60-62 对 price&gt;0 渲染“商业版”；view_aihub.py:83 提示仅商业版可用

