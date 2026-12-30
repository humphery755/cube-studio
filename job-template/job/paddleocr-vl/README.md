# paddleocr-vl

文档/图片 → Markdown（PaddleOCR-VL）。参数契约对齐官方 `05-任务模板/07-多媒体CV语音.md` paddleocr-vl 节。

## 支持格式与流程

| 格式 | 扩展名 | 处理 |
| --- | --- | --- |
| 图片 | png/jpg/jpeg | `PaddleOCRVL.predict`，防 OOM 自动缩放重试 |
| PDF | pdf | 直接 predict，多页拼接为一份 Markdown |
| DOCX | docx | 先 LibreOffice 转 PDF 再走 PDF 流程 |
| HTML | html/htm | 先 WeasyPrint 转 PDF 再走 PDF 流程 |

## 输入与输出

- 单文件：`--input_file_or_path` 填文件路径，结果写到 `{output_path}/paddleocr-vl-result/{原文件名}.md`。
- 多文件/目录：英文逗号分隔（中文逗号自动替换），目录递归 `docx/pdf/png/jpg/jpeg/html`，
  忽略隐藏文件与名为 `paddleocr-vl-result` 的目录，输出保持相对结构。

## 参数

| 参数 | 说明 | 默认 |
| --- | --- | --- |
| `--input_file_or_path` | 待识别文件/目录，多个用英文逗号分隔 | `./paddleocr` |
| `--output_path` | 结果保存目录（实际在其下 `paddleocr-vl-result/`） | `./paddleocr` |
| `--max_image_height` | 图片最大高度(px)，0=不限制（16G 显存建议 2000-3000） | `0` |
| `--max_image_width` | 图片最大宽度(px)，0=不限制 | `0` |

## 防 OOM

`_predict_image_with_auto_resize()` 仅对图片类生效：预缩放（按上限）→ 若仍 OOM 只清显存不重建
模型、按比例（每次 90%）缩小重试，最多 10 次；PDF/DOCX/HTML 由 PaddleOCR-VL 内部按页处理。

## 构建

依赖 `paddleocr[doc-parser]==3.8.0` + `paddlepaddle==3.2.1`（PaddleOCR-VL 需 paddleocr>=3.8.0、paddlepaddle>=3.2.1）+ onnxruntime/weasyprint 及 LibreOffice；
模型下载与依赖拉取需联网，网络不可达时 `build.sh` 构建失败属预期（如实记档，不静默跳过）。
镜像已构建推送：`registry.tydic.com/cube-studio/paddleocr-vl:20261226`（首次运行自动联网下载模型）。

## 测试

`cd job-template && PYTHONPATH=job/paddleocr-vl ../.venv/bin/python -m unittest discover -s job/paddleocr-vl/tests`
（桩 predictor 注入，不依赖真实模型）。