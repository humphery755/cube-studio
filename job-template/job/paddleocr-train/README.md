# paddleocr-train

基于 PaddleOCR PP-OCRv5 的文本识别（rec）/ 检测（det）训练与评估算子。

## 上游开源软件

| 能力 | 上游项目 | 许可证 | 集成方式 |
| --- | --- | --- | --- |
| PP-OCRv5 训练与评估 | [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | Apache-2.0 | 生成 `-o` 配置覆盖项，调用 `tools/train.py` / `tools/eval.py` |
| 深度学习框架 | [PaddlePaddle](https://github.com/PaddlePaddle/Paddle) | Apache-2.0 | 运行时依赖 |

镜像：`$HUBHOST/paddleocr-train:20270101`（默认 `ccr.ccs.tencentyun.com/cube-studio/paddleocr-train:20270101`），
工作目录 `/app`，启动命令 `python train.py`。镜像内 PaddleOCR 源码位于 `/opt/PaddleOCR`。

## 参数

| 参数 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `--task` | enum | `rec` | `rec` 文本识别 / `det` 文本检测 |
| `--dataset_dir` | str | `/mnt/{{creator}}/pipeline/example/paddleocr/dataset` | 数据集根目录 |
| `--pretrained_model` | str | 空 | 预训练模型前缀/目录；`--mode eval` 必填 |
| `--output_dir` | str | `/mnt/{{creator}}/pipeline/example/paddleocr/output` | 输出目录（`Global.save_model_dir`） |
| `--train_label_file` | str | `train.txt` | 训练标签文件（相对 `dataset_dir` 或绝对路径） |
| `--val_label_file` | str | `val.txt` | 验证标签文件 |
| `--model_size` | enum | `mobile` | `mobile` / `server`（选择官方 PP-OCRv5 配置） |
| `--config` | str | 空 | 自定义基础 yaml；留空按 `configs/{task}/PP-OCRv5/PP-OCRv5_{model_size}_{task}.yml` 取官方配置 |
| `--epochs` | int | `100` | 训练轮数 |
| `--batch_size` | int | `8` | 单卡 batch size |
| `--learning_rate` | float | `0.001` | 学习率 |
| `--img_height` | int | `48` | 训练图像高度（rec 常用 48；det 可配 640） |
| `--img_width` | int | `320` | 训练图像宽度（det 可配 640） |
| `--num_workers` | int | `4` | DataLoader 并发数 |
| `--resume` | str | 空 | 续训 checkpoint 目录/前缀（`Global.checkpoints`） |
| `--mode` | enum | `train` | `train` 训练 / `eval` 仅评估 |
| `--paddleocr_dir` | str | `/opt/PaddleOCR` | PaddleOCR 源码目录 |

## 数据集约定

- rec 标签文件：每行 `图片相对路径\t标注文本`（PP-OCR 官方 `SimpleDataSet` 格式）；
- det 标签文件：每行 `图片相对路径\t[{"transcription": "文本", "points": [[x1,y1],...]}]`。
- 训练/评估配置通过 `-o Train.dataset.data_dir=... Train.dataset.label_file_list=[...]` 等覆盖，
  不修改 PaddleOCR 源码与官方 yaml。

## 使用示例

```bash
# 训练 PP-OCRv5 mobile rec
python train.py --task rec --dataset_dir /data/ocr --train_label_file train.txt \
    --val_label_file val.txt --output_dir /data/out --epochs 50 --batch_size 8

# 评估已有模型
python train.py --task rec --mode eval --dataset_dir /data/ocr \
    --pretrained_model /data/out/best_accuracy --output_dir /data/eval
```

## 构建

```bash
cd job-template && bash job/paddleocr-train/build.sh
```

克隆 PaddleOCR 与安装 PaddlePaddle 需联网；网络不可达时构建失败属预期（不静默跳过）。

## 测试

```bash
cd job-template && PYTHONPATH=job/paddleocr-train ../.venv/bin/python -m unittest discover -s job/paddleocr-train/tests
```
