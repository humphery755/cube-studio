# app1：AIHub 参考应用（合成图形图像分类）

AIHub 应用的标准参考实现：一份 `app.py`（继承 `Model`）描述基础信息、训练、推理、示例数据集、
自动化标注与流推理，由平台上层的「一键开发 / 一键微调 / 部署 web」直接消费。

## 目录构成

| 文件 | 说明 |
| --- | --- |
| `app.py` | 应用主体（`App1_Model(Model)`），`model = App1_Model()`；`python app.py` 启动服务 |
| `Dockerfile` | 应用镜像（安装 cubestudio SDK + sklearn/numpy/pillow/fastapi/uvicorn/gradio/celery） |
| `init.sh` | 场景初始化脚本（时区、默认 `MODEL_PATH`） |
| `example.jpg` | 模型市场卡片样式图与推理示例输入 |
| `build.sh` | 从仓库根目录构建并推送 `ccr.ccs.tencentyun.com/cube-studio/aihub:app1` |

## 模型说明（不依赖外网权重）

- 任务：三类合成图形（`circle` / `square` / `triangle`）48×48 RGB 图像分类；
- 数据：`set_dataset` 本地随机合成（随机底色/前景色/位置/尺寸），生成 `dataset.csv` + `images/*.png`；
- 模型：特征为 16×16 灰度缩略图 + 三通道颜色直方图，`sklearn.linear_model.LogisticRegression` 训练；
- 产物：`<save_model_dir>/model.pkl`（分类器与类别）与 `metrics.json`（验证集 accuracy 等）。

## 命令

```bash
python app.py info                                  # 生成 info.json（注册到模型市场）
python app.py dataset --save_dataset_dir dataset    # 生成示例数据集
python app.py train --save_dataset_dir dataset --save_model_dir model --epochs 200
python app.py inference --image example.jpg         # 加载 model/ 并推理
python app.py web --save_model_dir model            # FastAPI + Gradio 服务（默认端口 80）
```

## 平台接口（运行时）

- 同步推理：`POST /aihub/app1/api/model/app1/version/v20270101/`，body `{"image": "example.jpg"}`；
- 异步推理：`POST/GET/DELETE /aihub/app1/api/async/`（需容器配置 `REDIS_URL`，Celery + Redis）；
- 自动化标注：`GET /labelstudio/health`、`POST /labelstudio/setup`、`POST /labelstudio/predict`；
- Web 界面：`/gradio/aihub/app1/`。

> 环境受限说明：镜像构建与 k8s 部署需可用的镜像仓库与集群（`build.sh` / 平台一键部署），
> 本仓库只交付可执行代码与单测；Web/Gradio 界面依赖安装 `gradio`（运行时缺失会显式报错）。
