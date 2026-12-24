# model_convert（PyTorch/YOLO → ONNX → 部署格式）

ML/DL 模型服务化链的转换环：train → model_register → **model_convert** → deploy-service。

## 流程

```
PyTorch / YOLO ──► ONNX（基线，自动包含）──► (可选) INT8 动态量化
                                     └► 按 --export_format 分发：openvino | engine
```

- `--model_type yolo`：ultralytics export（固定 imgsz=640 / opset=12 / dynamic / simplify / nms）。
- `--model_type torch`：TorchScript / 完整 nn.Module 导出（动态轴）+ onnxruntime 数值校验；
  state_dict 需架构建模，首版显式报错（按需档）。
- **错误隔离**：单个 backend 失败不影响其它格式；只要有失败，进程以退出码 2 结束。

## 参数

| 参数 | 说明 | 默认 |
| --- | --- | --- |
| `--model_type` | `yolo` / `torch` | `torch` |
| `--model_path` | 待转换模型（.pt/.pth） | 必填 |
| `--export_model_path` | 导出 ONNX 完整路径，其它产物落同目录同前缀 | 必填 |
| `--export_format` | 逗号分隔：`onnx,openvino,ncnn,mnn,tflite,rknn,engine,lib`（onnx 自动包含） | `onnx` |
| `--arch` / `--input_name` / `--output_name` | torch 架构与 ONNX IO 名（none 自动推断） | 空 |
| `--do_quantize` | 生成 INT8 动态量化 ONNX | `false` |
| `--onnx2engine` | 额外生成 TensorRT engine（需 GPU） | `false` |
| `--rknn_target_platform` / `--lib_target` / `--lib_precision` / `--lib_name` | 按需档参数 | 见 start.py |

## 输出（BASE = export_model_path 去掉 .onnx）

| 格式 | 产物 |
| --- | --- |
| onnx | `--export_model_path` |
| INT8 量化 | `BASE-int8.onnx` |
| openvino | `BASE_openvino/model.xml` + `model.bin` |
| engine | `BASE-FP32.engine` + `BASE-FP16.engine` |

## 按需档（未随首版镜像构建）

NCNN / MNN / TFLite / RKNN / lib（跨平台 SDK 库）——声明了这些格式会显式失败（退出码 2），
不静默跳过。需要时在 Dockerfile 追加对应工具链（ncnn/mnn/onnx2tf/rknn-toolkit2/cmake+mingw）。

## 测试

```bash
cd job-template && PYTHONPATH=job/model_convert ../.venv/bin/python -m unittest discover -s job/model_convert/tests
```
