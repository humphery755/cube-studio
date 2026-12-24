# 小模型域 批次 S-B（S1+S2）实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** 复活 9 条悬空种子——vision-process 算子族（7 种图像处理 + 质量评估）与 model_convert 算子（双模式输入 + 多 backend 分发），目录/脚本/schema/镜像/测试全链。
**Architecture:** 全新算子目录（零原始逻辑文件改动）；S1 用 PIL+numpy+scipy（零 cv2/skimage）；S2 start.py 分发 + backends 注册表 + 错误隔离退出码 2。
**Tech Stack:** Python 3.11 宿主机单测（PIL 13/numpy/scipy/matplotlib 已备）；torch 链 mock 单测。
**Spec:** `docs/superpowers/specs/2026-12-24-small-model-batch-sb-design.md`

## Global Constraints

- 反假成功：无输入图/无产出/声明未构建 backend → 非 0 退出（退出码 2 为 backend 失败约定）。
- 非法 deal_kwarg / 未支持色彩空间 / 非法 augmentation 类型 → 显式报错，禁静默忽略。
- 种子 JSON 只做条目级 force_update（8+1 条），不动其它条目。
- 单测跑法：`cd job-template && PYTHONPATH=job/vision-process ../.venv/bin/python -m unittest discover -s job/vision-process/tests`（model_convert 同理）。

## Review Focus

1. input_dir 无图/含子目录混合非图像文件 → 递归收集须过滤扩展名且空集显式报错。
2. deal_arg 语义随 deal_type 变（int/float/WxH/enum/比例）→ 解析错误须含期望格式文案。
3. PSNR 同图 = inf、SSIM 窗口边界（图小于窗 11）→ 指标实现的边界行为有断言。
4. export_format 大小写/空格/重复项 → 规范化后再分发。
5. BASE 推导（export_model_path 无 .onnx 后缀/多级目录）→ 路径拼接断言。

---

### Task 1: S1 launcher.py——7 种图像处理

**Files:**
- Create: `job-template/job/vision-process/launcher.py`
- Test: `job-template/job/vision-process/tests/test_deals.py`

**Interfaces:**
- Produces: `parse_kwarg(s)`（`k=v,k=v` → dict，非法 raise ValueError）；`apply_deal(img, deal_type, deal_arg, kwargs)` → PIL Image；`iter_images(input_dir)` → 有序路径列表（空集 raise）；`main(argv)`（argparse 六参数，处理后统计输出）。

- [ ] Step 1: 失败测试：7 种处理各一用例（合成 RGB 小图断言输出尺寸/模式/像素性质：blur 模糊化、resize 尺寸、normalize 值域、equalize 直方图、gray 模式 L、cropping 尺寸、flip 像素镜像）；kwarg 解析 3 用例（合法/缺值/非法键）；空目录报错用例。
- [ ] Step 2: RED。
- [ ] Step 3: 实现 launcher.py（PIL+numpy，按设计 4.1 参数表）。
- [ ] Step 4: GREEN。
- [ ] Step 5: commit `feat: vision-process 图像批处理算子(7 种 deal_type, S1)`

### Task 2: S1 image-data-check.py——质量评估

**Files:**
- Create: `job-template/job/vision-process/image-data-check.py`（文件名照官方连字符；tests 经 importlib.spec_from_file_location 加载）
- Test: `job-template/job/vision-process/tests/test_metrics.py`

**Interfaces:**
- Produces: `basic_metrics(img)` → dict（分辨率/宽高比/亮度/清晰度/对比度/过曝欠曝/熵/RGB 均值/边缘密度）；`ahash(img)`/`hamming`；`psnr(a,b)`、`ssim(a,b)`（窗口 11，边界图缩窗）；`main(argv)`（五参数，产出三件套）。

- [ ] Step 1: 失败测试：纯色图熵≈0/对比度≈0；模糊图清晰度 < 原图；psnr(x,x)=inf、psnr 随噪声下降；ssim(x,x)=1、ssim(x,噪声)<1；aHash 相同图汉明 0、差异图 >5；无图目录报错。
- [ ] Step 2: RED。
- [ ] Step 3: 实现（scipy.ndimage laplace/uniform_filter/sobel；matplotlib Agg 后端出图；输出文件三件套）。
- [ ] Step 4: GREEN。
- [ ] Step 5: commit `feat: vision-process 图片质量评估(基础指标+PSNR/SSIM, S1)`

### Task 3: S1 镜像与种子

**Files:**
- Create: `job-template/job/vision-process/Dockerfile`、`build.sh`、`README.md`
- Modify: `myapp/init/init-job-template.json`（8 条 force_update）

- [ ] Step 1: Dockerfile（python:3.11-slim + pillow/numpy/scipy/matplotlib）+ build.sh（对齐 data-process 先例）+ README（含 deal_type×参数表与按需档说明）。
- [ ] Step 2: 种子 8 条：force_update: true、image_name 真实镜像、command 固化 deal_type（quality-assessment 条 command 用 image-data-check）、args 补齐（输入/输出/deal_arg/kwarg schema）、describe 去「(商业版)」。
- [ ] Step 3: 种子契约测试跑（myapp/tests/admin/ 既有种子契约套件）。
- [ ] Step 4: commit `feat: vision-process 镜像构建物与种子 force_update(8 条, S1)`

### Task 4: S2 start.py——分发与错误隔离

**Files:**
- Create: `job-template/job/model_convert/start.py`
- Test: `job-template/job/model_convert/tests/test_start.py`

**Interfaces:**
- Produces: `parse_formats(s)`（逗号串→有序去重集，含大小写/空格规范化，onnx 自动补入）；`derive_base(export_model_path)`；`run_backends(formats, ctx)`（错误隔离：失败收集不中断，返回 (成功清单, 失败清单)）；`main(argv)`（12 参数照官方表；结束时有失败 sys.exit(2)）；UNBUILT 集显式报错入失败清单。

- [ ] Step 1: 失败测试：formats 规范化 3 用例；BASE 推导 3 用例（标准/无后缀/深层目录）；隔离（backend A 抛异常 B 正常 → B 产物在、退出码 2）；UNBUILT 格式入失败且文案含「未构建」；onnx 自动补入。
- [ ] Step 2: RED。
- [ ] Step 3: 实现 start.py 骨架（backends 先桩：注册表接口就位，Task 5 填实）。
- [ ] Step 4: GREEN。
- [ ] Step 5: commit `feat: model_convert 转换入口(多 backend 分发+错误隔离+退出码 2, S2)`

### Task 5: S2 backends 与 verify

**Files:**
- Create: `job-template/job/model_convert/backends/__init__.py`（注册表）、`backends/onnx_export.py`、`backends/quantize.py`、`backends/openvino.py`、`backends/engine.py`、`verify/numeric_check.py`
- Create: `Dockerfile`、`build.sh`、`README.md`
- Modify: `myapp/init/init-job-template.json`（model-convert 条 force_update）
- Test: `job-template/job/model_convert/tests/test_backends_mock.py`

**Interfaces:**
- Produces: 每 backend `convert(ctx) -> 输出路径列表`（ctx 含 model_type/model_path/base/export_model_path/量化开关等）；`load_model_from_file`（torch 三态）；`torch_to_onnx`（动态轴导出）；`verify_onnx_close`（onnxruntime vs torch 前向相对误差阈值断言）。

- [ ] Step 1: 失败测试（mock torch/onnxruntime）：backend 注册表四键；quantize 调用 quantize_dynamic 参数（QInt8/per_channel）；openvino 调 ovc 命令形态；engine 调 trtexec 且产物路径 BASE-FP32/FP16.engine；verify 阈值超限 raise。
- [ ] Step 2: RED。
- [ ] Step 3: 实现（yolo: ultralytics YOLO(model_path).export 固定参数；torch: 三态加载；依赖 import 放函数内——未装时 backend 显式报错入失败清单而非 import 崩）。
- [ ] Step 4: GREEN + Dockerfile/build.sh/README（按需档说明）+ 种子（command `python3 start.py`、12 参数 args、镜像名）。
- [ ] Step 5: commit `feat: model_convert backends(ONNX/INT8/OpenVINO/TensorRT)与种子(S2)`

### Task 6: 集成验收 + 全量回归

**Files:** Create: `tests/vision_process_check.py`（根级集成档，对齐既有检查脚本位置）

- [ ] Step 1: 脚本：临时目录合成 20 张图（含重复对/模糊/纯色）→ launcher 7 种 deal_type 逐个跑（subprocess 调 python launcher.py）→ 输出结构断言 → check 全指标（--reference）→ 三件套产物断言（json 键/csv 列名/plots 文件数）→ 清理；model_convert 段记档 SKIP（无 torch 环境，命令形态与退出码已由单测锚定）。
- [ ] Step 2: 本地跑通。
- [ ] Step 3: 全量回归（S1/S2 单测 + 既有 views/utils/算子套件）。
- [ ] Step 4: commit `feat: S-B 集成验收(vision-process 本地真跑+model_convert 记档)`
