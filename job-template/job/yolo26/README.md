# yolo26

YOLO26 目标检测算子（训练 / 评估 / 推理服务）。

## 上游开源软件

| 能力 | 上游项目 | 许可证 | 集成方式 |
| --- | --- | --- | --- |
| 训练 / 推理 / 权重导出 | [Ultralytics YOLO](https://github.com/ultralytics/ultralytics) | AGPL-3.0 | `YOLO(weights).train/predict/plot` 薄封装 |
| HTTP 推理服务 | [FastAPI](https://github.com/fastapi/fastapi) | MIT | 8080 端口路由 |
| 上传推理页面 | [Gradio](https://github.com/gradio-app/gradio) | Apache-2.0 | `/gradio` 挂载 |
| RTSP 实时流 demo | [MediaMTX](https://github.com/bluenviron/mediamtx) + ffmpeg | MIT / LGPL | 容器内进程 |

镜像：`$HUBHOST/yolo26:20270101`（默认 `ccr.ccs.tencentyun.com/cube-studio/yolo26:20270101`），工作目录 `/yolo26`。

## 训练（`python train.py`）

把 Ultralytics 训练封装为平台模板，训练完成后将 `best.pt` 拷贝到 `--save_model_path`，并写
`/metric.json`（`results.png` 存在时附带）。

| 参数 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `--train` | str | 空 | 训练数据集配置地址（txt/yaml/目录） |
| `--val` | str | 空 | 验证数据集配置地址 |
| `--classes` | str | COCO 80 类 | 目标类别，逗号分隔 |
| `--batch_size` | int | `16` | batch size |
| `--epochs` | int | `300` | 训练轮数（官方界面曾写作 `--epoch`，注册模板统一用 `--epochs`） |
| `--weights` | str | `/yolo26/yolo26n.pt` | 预训练权重（`/yolo26/yolo26{n,s,m,l,x}.pt` 或自有微调模型） |
| `--save_model_path` | str | 空 | 最优模型保存路径（必填） |
| `--worker` | int | `8` | 数据加载并发数 |
| `--img_size` | str | `640` | 图像尺寸，单值或 `宽,高` |

续训：`WORKFLOW_NODE_NAME` 不以 `(0)` 结尾且上一轮训练目录存在 `last.pt` 时自动 `resume=True`。

## 评估（`python eval-yolo.py`）

自动算 mAP@IoU / Precision / Recall / F1（VOC 2010+ all-point 插值 AP），写
`evaluation_results.csv`、`evaluation_results.json`、`evaluation_charts.png`（`--output` 非空时）
与 `/metric.json`（`EVAL_METRIC_PATH` 可覆盖）。

| 参数 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `--model` | str | `/yolo26/yolo26n.pt` | YOLO 模型文件 |
| `--root` | str | 空 | 数据集根目录（自动发现 `images/` 与 `labels/`），逗号分隔多目录 |
| `--images_dir` / `--labels_dir` | str | 空 | 与 `--root` 二选一 |
| `--imgsz` | int | `640` | 推理短边尺寸 |
| `--conf_thres` | float | `0.25` | 置信度阈值 |
| `--iou_thres` | float | `0.5` | mAP 的 IoU 阈值 |
| `--output` | str | 空 | 输出目录，留空仅控制台显示 |

## 推理服务（`python server.py`）

- 8080 端口 FastAPI：`/v1/models/{MODEL_NAME}/versions/{MODEL_VERSION}/predict`（body `{"image": base64}`）、
  `/demo/predict`、`/labelstudio/{predict,setup,health}`、`/` → `/gradio`。
- 响应：`{labels, scores, xywhs, orig_shape: [w, h]}`，`xywhs` 为归一化中心框，详见 `yolo26_api.md`。
- 环境变量：`MODELPATH` / `KUBEFLOW_MODEL_PATH`（默认 `/yolo26/yolo26n.pt`）、`KUBEFLOW_MODEL_NAME`（默认 `yolo26`）、
  `KUBEFLOW_MODEL_VERSION`（默认 `v20270101`）。
- RTSP：`python server.py --rtsp demo`（内置两路示例流，自动拉起 MediaMTX + ffmpeg）或
  `--rtsp rtsp://a,rtmp://b/live/x` / `RTSP_URLS=...`；启用后 `/` 为多路网格页，新增
  `/rtsp/stream/{idx}`（MJPEG）与 `/rtsp/health`。每路流独立子进程（`spawn`）各自加载模型。

## 构建

```bash
cd job-template && bash job/yolo26/build.sh
```

依赖拉取与权重下载需联网；网络不可达时构建失败属预期（不静默跳过）。

## 测试

```bash
cd job-template && PYTHONPATH=job/yolo26 ../.venv/bin/python -m unittest discover -s job/yolo26/tests
```
