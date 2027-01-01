# swinb-train

CascadeMaskRCNN-SwinB 实例分割/检测训练与评估算子。

## 上游开源软件

| 能力 | 上游项目 | 许可证 | 集成方式 |
| --- | --- | --- | --- |
| 检测/实例分割训练与评估 | [MMDetection](https://github.com/open-mmlab/mmdetection) | Apache-2.0 | 渲染配置模板后调用 `tools/train.py` / `tools/test.py` |
| Swin-B Backbone 预训练权重 | [Swin Transformer](https://github.com/microsoft/Swin-Transformer) | MIT | `swin_base_patch4_window7_224.pth` |

镜像：`$HUBHOST/swinb-train:20270101`（默认 `ccr.ccs.tencentyun.com/cube-studio/swinb-train:20270101`），
工作目录 `/app`，启动命令 `python train.py`。镜像内 MMDetection 源码位于 `/opt/mmdetection`。

## 参数

| 参数 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `--model_dir` | str | 空 | Swin-B 预训练权重目录（空则用官方 ImageNet URL；取目录内 `swin*base*.pth` 或首个 `.pth`） |
| `--output_dir` | str | `/mnt/{{creator}}/pipeline/example/swinb/output` | 输出目录（运行配置与 checkpoint） |
| `--train_ann_file` | str | `/mnt/{{creator}}/pipeline/example/swinb/annotations/train.json` | 训练集 COCO 标注 JSON |
| `--eval_ann_file` | str | `/mnt/{{creator}}/pipeline/example/swinb/annotations/val.json` | 验证集 COCO 标注 JSON |
| `--train_img_prefix` | str | `/mnt/{{creator}}/pipeline/example/swinb/images/train` | 训练图片目录 |
| `--eval_img_prefix` | str | `/mnt/{{creator}}/pipeline/example/swinb/images/val` | 验证图片目录 |
| `--num_classes` | int | `80` | 类别数（写入 3 个 bbox_head 与 mask_head） |
| `--epochs` | int | `12` | 训练轮数 |
| `--batch_size` | int | `2` | 单卡 batch size |
| `--learning_rate` | float | `0.0001` | AdamW 学习率 |
| `--workers` | int | `2` | DataLoader 并发数 |
| `--img_scale` | str | `1333,800` | Resize `宽,高` |
| `--mode` | enum | `train` | `train` 训练 / `eval` 仅评估 |
| `--tools_dir` | str | `/opt/mmdetection` | MMDetection 源码目录 |
| `--config` | str | 空 | 自定义配置模板（与内置模板相同占位符 `{{...}}`）；留空用内置 Swin-B 模板 |
| `--checkpoint` | str | 空 | eval 模式权重；留空自动取 `output_dir` 下最新 `.pth` |

## 配置模板

`configs/cascade_mask_rcnn_swinb_template.py` 基于 MMDetection 官方
`cascade-mask-rcnn_r50_fpn` 配置：backbone 替换为 Swin-B（`embed_dims=128, depths=[2,2,18,2],
num_heads=[4,8,16,32]`），neck `in_channels=[128,256,512,1024]`，并注入 COCO 数据集路径与训练超参。
每次运行渲染为 `<output_dir>/_runtime_swinb_config.py`，不改上游源码。

## 使用示例

```bash
python train.py --train_ann_file /data/train.json --eval_ann_file /data/val.json \
    --train_img_prefix /data/images/train --eval_img_prefix /data/images/val \
    --num_classes 3 --output_dir /data/swinb-out --epochs 12
python train.py --mode eval --eval_ann_file /data/val.json \
    --eval_img_prefix /data/images/val --output_dir /data/swinb-out
```

## 构建

```bash
cd job-template && bash job/swinb-train/build.sh
```

MMDetection/mmcv 安装与权重下载需联网；网络不可达时构建失败属预期（不静默跳过）。

## 测试

```bash
cd job-template && PYTHONPATH=job/swinb-train ../.venv/bin/python -m unittest discover -s job/swinb-train/tests
```
