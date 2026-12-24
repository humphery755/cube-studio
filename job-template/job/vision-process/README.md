# vision-process（图像批处理 + 图片质量评估）

DL/CV 训练数据制备：质量评估筛图 → 批处理归一 → yolo 族训练算子。

## 图像批处理（`launcher.py`）

对 `--input_dir` 递归图像执行单一处理后按原目录结构写入 `--save_dir`。

| `--deal_type` | `--deal_arg`（一级） | `--deal_kwarg`（二级 k=v,k=v） |
| --- | --- | --- |
| blur | 高斯核直径 px（默认 5） | — |
| resize | 目标短边 int（保持比例，默认 640）或 `WxH` 精确尺寸 | `keep_ratio=true` 时 WxH 按框内等比 |
| normalize | 值域拉伸目标上限（占位，固定 255） | `per_channel=true/false`（默认 true） |
| equalize | — | — |
| cvtcolor | `gray` / `rgb` / `hsv`（bgr 显式报错：PNG/JPG 无 BGR 容器） | — |
| cropping | `WxH` 或比例（0-1]） | `anchor=center/random` |
| augmentation | `flip` / `rotate` / `brightness` | `direction=horizontal/vertical`、`degree=`、`factor=` |

## 图片质量评估（`image-data-check.py`）

- 基础指标（始终）：分辨率/宽高比/亮度/清晰度(Laplacian 方差)/对比度/过曝欠曝比例/熵/RGB 均值/边缘密度。
- 近似重复：`--hash-dup true`（aHash 汉明距离 ≤5 分组）。
- 全参考：`--reference <图>` 时计算 PSNR + SSIM。
- 产出：`quality_report.json`（含 duplicates 分组）、`quality_metrics.csv`、`plots/`（`--plots false` 跳过）。

## 按需档（未随首版镜像构建）

BRISQUE / NIQE（无参考）、MS-SSIM / LPIPS / CLIP 距离（全参考）——依赖重（pyiqa/torch），需要时在 Dockerfile 追加安装并在 describe 注明。

## 测试

```bash
cd job-template && PYTHONPATH=job/vision-process ../.venv/bin/python -m unittest discover -s job/vision-process/tests
```
