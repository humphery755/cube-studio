# vit-train

ViT 图像分类训练与评估算子。

## 上游开源软件

| 能力 | 上游项目 | 许可证 | 集成方式 |
| --- | --- | --- | --- |
| ViT 模型与训练器 | [HuggingFace transformers](https://github.com/huggingface/transformers) | Apache-2.0 | `ViTForImageClassification` + `Trainer` 薄封装 |
| 预训练权重来源 | HuggingFace Hub / ModelScope 镜像 / 本地目录 | — | `--model_dir` 接受 Hub 模型名或本地路径 |

镜像：`$HUBHOST/vit-train:20270101`（默认 `ccr.ccs.tencentyun.com/cube-studio/vit-train:20270101`），
工作目录 `/app`，启动命令 `python train.py`。

## 参数

| 参数 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `--model_dir` | str | `google/vit-base-patch16-224` | 预训练模型名或本地目录 |
| `--dataset_dir` | str | `/mnt/{{creator}}/pipeline/example/vit/dataset` | 数据集根目录 |
| `--output_dir` | str | `/mnt/{{creator}}/pipeline/example/vit/output` | 模型与 `metrics.json` 输出目录 |
| `--train_split` | float | `0.8` | 训练集比例（无 train/val 子目录时生效） |
| `--eval_split` | float | `0.2` | 评估集比例 |
| `--num_classes` | int | `0` | 类别数，`0` 按数据集类别子目录自动推断 |
| `--epochs` | int | `10` | 训练轮数 |
| `--batch_size` | int | `16` | batch size |
| `--learning_rate` | float | `2e-5` | 学习率 |
| `--img_size` | int | `224` | 输入图像尺寸 |
| `--num_workers` | int | `4` | DataLoader 并发数 |
| `--seed` | int | `42` | 随机种子 |
| `--mode` | enum | `train` | `train` 训练 / `eval` 加载 `output_dir` 模型评估 |

## 数据集布局

- 单目录：`<dataset_dir>/<class_name>/*.jpg`，按 `--train_split/--eval_split` 比例随机划分（`--seed` 可复现）；
- 双子目录：`<dataset_dir>/train/<class_name>/*` + `<dataset_dir>/val/<class_name>/*`（或 `eval/`），直接按目录取数据。
- 输出：`output_dir` 保存模型、processor 与 `metrics.json`（`accuracy`、`classes`、`num_train`、`num_eval`）。

## 使用示例

```bash
python train.py --model_dir google/vit-base-patch16-224 --dataset_dir /data/images \
    --output_dir /data/vit-out --epochs 5 --batch_size 16
python train.py --mode eval --dataset_dir /data/images --output_dir /data/vit-out
```

## 构建

```bash
cd job-template && bash job/vit-train/build.sh
```

依赖与预训练权重拉取需联网；网络不可达时构建失败属预期（不静默跳过）。

## 测试

```bash
cd job-template && PYTHONPATH=job/vit-train ../.venv/bin/python -m unittest discover -s job/vit-train/tests
```
