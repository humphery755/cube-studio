# 小模型域 批次 S-B（S1 vision-process + S2 model_convert）设计

> 日期：2026-12-24。依据：`docs/功能核查/11-缺口需求设计/02-小模型.md` S1/S2（已用户确认）。无人值守推进（用户「继续」）。
> 纪律（用户 2026-12-24 指令）：少改原始文件——两个算子均为全新目录（零原始逻辑文件改动）；唯一原始文件改动是种子 JSON 的条目级 force_update（数据变更，add-only 语义内）。

## 1. 意图

复活 9 条悬空种子（vision-process 8 条 + model-convert 1 条）：目录、入口脚本、参数 schema、镜像构建、测试全链自研，照官方规格（`cube-studio-docs/docs/05-任务模板/07-多媒体CV语音.md` vision-process 节、`06-模型服务化.md` model-convert 节）。

## 2. 目标 / 非目标 / 反目标

**目标**
- S1：`job-template/job/vision-process/`——launcher.py（7 种 deal_type 批处理）+ image-data-check.py（基础指标 + PSNR/SSIM 全参考）+ Dockerfile/build.sh + tests + 8 条种子 force_update（args 完整化）。
- S2：`job-template/job/model_convert/`（下划线，种子现值）——start.py（双模式输入 + 多 backend 分发 + 错误隔离 + 失败退出码 2）+ backends/（首版 onnx/quantize/openvino/engine 四件 + 未构建档显式拒绝）+ verify（数值校验）+ Dockerfile/build.sh + tests + 种子 force_update（command 改 `python3 start.py`）。

**非目标**：BRISQUE/NIQE/LPIPS/CLIP（按需档，种子 describe 注明）；NCNN/MNN/TFLite/RKNN/lib backend（choice 全列，实现档位镜像构建说明注明）；镜像实际构建与推仓（build.sh 就位即可，构建需联网拉 base——记档按需）。

**反目标**：算子不产出还标成功；声明了未构建的 backend 静默跳过（必须显式报错 + 退出码 2）；非法 deal_kwarg 静默忽略。

## 3. 约束与裁决（my calls）

- **S1 依赖面**：PIL + numpy + scipy（SSIM/PSNR 自实现，零 cv2/skimage 依赖）+ matplotlib（plots）——宿主机 venv 全有，本地集成可真跑。官方两镜像 tag（处理 20240601/评估 20260101）合并为首版单镜像（依赖同族，分镜像无收益）。
- **S1 deal_kwarg 形态**：`k=v,k=v` 逗号串（官方只说「二级参数」）——解析失败显式报错；各 deal_type 的 kwarg 键见参数表。
- **S2 首版 backend 集**：onnx（基线，自动包含）+ quantize（onnxruntime.quantization）+ openvino + engine（trtexec）。yolo 模式走 ultralytics export；torch 模式走 TorchScript/nn.Module/state_dict 三态加载 + torch.onnx.export + 数值校验（onnxruntime 对比 torch 前向，相对误差阈值断言）。
- **S2 未构建 backend 语义**：export_format 含 ncnn/mnn/tflite/rknn/lib 而镜像未装 → 该 backend 显式报「本镜像未构建 <fmt> backend（见 build.sh 按需档说明）」+ 计入失败 → 退出码 2（不静默跳过——种子 choice 全列是给用户看的全集，运行时诚实）。
- **S2 单测层**：宿主机无 torch/onnxruntime——start 的参数解析/格式分发/错误隔离/退出码/输出路径推导（BASE 语义）纯逻辑单测；backends 以 mock 测调用契约；导出链真跑留集成档（装 torch 的环境或构建镜像后）。
- **种子条目**：8+1 条 force_update: true（存量行才更新）；image_name 改真实镜像名（vision-process/model-convert，tag 用构建日期）；vision 7 条 command 固化各自 `--deal_type`；describe 去掉「(商业版)」后缀。

## 4. 实现设计

### 4.1 S1 launcher.py（7 种处理）

| deal_type | deal_arg（一级） | deal_kwarg（二级） | 实现 |
|---|---|---|---|
| blur | 高斯核直径 px（int，默认 5） | sigma（float，0=自动） | PIL ImageFilter.GaussianBlur |
| resize | 目标尺寸（int 短边或 WxH） | keep_ratio=true/false | PIL thumbnail/resize |
| normalize | 目标均值（float，默认 127.5） | std（float，默认 127.5） | numpy 归一 |
| equalize | （忽略） | mask=bool | PIL ImageOps.equalize |
| cvtcolor | 目标空间 gray/rgb/hsv/bgr | — | PIL convert / numpy 通道换序 |
| cropping | 尺寸 WxH 或比例 0.5 | anchor=center/随机 | PIL crop |
| augmentation | 类型 flip/rotate/brightness | degree=、factor= | PIL transpose/rotate/ImageEnhance |

- 遍历 input_dir 递归图像（jpg/png/bmp/webp），处理后保持相对目录结构写 save_dir；无输入图显式报错（非 0 退出）。
- 输出统计到 stdout（N 张处理完成）。

### 4.2 S1 image-data-check.py（质量评估）

- 基础指标（每图）：分辨率/宽高比/亮度均值/清晰度（Laplacian 方差，scipy.ndimage.laplace）/对比度（std）/过曝欠曝比例/熵（灰度直方图）/RGB 均值/边缘密度（sobel 非零比）。
- 近似重复：aHash 16x16 汉明距离 ≤5 分组（--hash-dup）。
- 全参考（--reference）：PSNR + SSIM（scipy.ndimage.uniform_filter 窗实现，官方窗口 11）。
- 输出：quality_report.json（含 duplicates 分组）、quality_metrics.csv（列名对齐官方）、plots/（每指标直方图+箱线图，matplotlib）。
- --plots false 跳图表；目录无图显式报错。

### 4.3 S2 start.py + backends/

- 参数表照官方 12 项全列（含按需档参数，choice 注明档位）。
- 流程：parse → model_type 分流（yolo: ultralytics export 固定 imgsz=640/opset=12/dynamic/simplify/nms；torch: load 三态 → torch.onnx.export 默认动态轴）→ onnx 基线 → 量化（可选）→ 按 export_format 分发 backends → verify（onnxruntime 数值校验）→ 失败汇总退出码 2。
- `backends/__init__.py`：BACKENDS 注册表 {'onnx':…, 'quantize':…, 'openvino':…, 'engine':…} + UNBUILT = {'ncnn','mnn','tflite','rknn','lib'}。
- 错误隔离：每 backend try/except Exception 记录 traceback 继续下一个；结束时有失败 → print 汇总 + sys.exit(2)。
- 输出路径 BASE 语义照官方表（--export_model_path 去掉 .onnx）。

### 4.4 测试

- S1：`tests/test_deals.py`（7 种处理合成小图输入→输出断言）、`tests/test_metrics.py`（指标数值断言：纯色图熵≈0、模糊后清晰度下降、PSNR 同图=inf、SSIM 同图=1）、`tests/test_launcher_args.py`（参数解析/kwarg 解析错误）。
- S2：`tests/test_start.py`（分发/隔离/退出码/BASE 推导纯逻辑）、`tests/test_backends_mock.py`（调用契约）。
- 集成：`tests/vision_process_check.py`（本地真跑：合成图 20 张 → 7 种处理 + 全指标 + 报告产物断言）——宿主机可跑；model-convert 真跑记档按需（镜像构建后）。
- 跑法：`cd job-template && PYTHONPATH=job/vision-process ../.venv/bin/python -m unittest discover -s job/vision-process/tests`。

## 5. 验收（对齐需求设计原文）

- S1：8 条种子 force_update 后 args 完整；样例图目录跑通 7 种处理与首版指标评估，输出含官方约定的 quality_report.json/quality_metrics.csv/plots/。
- S2：种子 command 指向 start.py 且 args 完整；yolo 与 torch 两模式单测契约层各覆盖；多格式导出单 backend 失败退出码 2、其余产物完好（单测锚定）。

## 6. 遗留给计划

- 镜像构建验证（联网拉 base 依赖）——build.sh 就位，构建记档按需。
- S2 真跑集成（torch 环境或镜像内）——后续 Argo/k8s 环境就绪时与 S-B 集成脚本合并验证。
