# paddlespeech-train

基于 PaddleSpeech FastSpeech2 的 TTS 微调 / 训练 / Gradio 推理算子。

## 上游开源软件

| 能力 | 上游项目 | 许可证 | 集成方式 |
| --- | --- | --- | --- |
| FastSpeech2 声学模型训练与推理 | [PaddleSpeech](https://github.com/PaddlePaddle/PaddleSpeech) | Apache-2.0 | 生成训练配置后调用 `paddlespeech/t2s/exps/fastspeech2/train.py`；推理用 `TTSExecutor` |
| 深度学习框架 | [PaddlePaddle](https://github.com/PaddlePaddle/Paddle) | Apache-2.0 | 运行时依赖 |
| 推理界面 | [Gradio](https://github.com/gradio-app/gradio) | Apache-2.0 | `server.py` |

镜像：`$HUBHOST/paddlespeech-train:20270101`（默认 `ccr.ccs.tencentyun.com/cube-studio/paddlespeech-train:20270101`），
工作目录 `/app`，启动命令 `python train.py`。镜像内 PaddleSpeech 源码位于 `/opt/PaddleSpeech`。

## 参数

| 参数 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `--language` | enum | `zh` | 语种 `zh` / `en` |
| `--dataset_dir` | str | `/mnt/{{creator}}/pipeline/example/paddlespeech/dataset` | PaddleSpeech 预处理后的数据集目录 |
| `--pretrained_model_dir` | str | 空 | 预训练 checkpoint 目录（含 `snapshot_iter_*.pdz` + `records.jsonl`） |
| `--tools_dir` | str | `/opt/PaddleSpeech` | PaddleSpeech 源码目录（空则尝试从已安装包定位） |
| `--output_dir` | str | `/mnt/{{creator}}/pipeline/example/paddlespeech/output` | 输出目录（checkpoint 与 `run_config.yaml`） |
| `--epochs` | int | `200` | 训练轮数（`max_epoch`） |
| `--batch_size` | int | `64` | batch size |
| `--learning_rate` | float | `0.001` | 学习率 |
| `--config` | str | 空 | 自定义基础 yaml；留空用内置 `conf/fastspeech2.yaml`（源自官方 aishell3 配置） |
| `--ngpu` | int | `1` | GPU 数量（0=CPU） |
| `--num_workers` | int | `2` | DataLoader 并发数 |
| `--seed` | int | `10086` | 随机种子 |
| `--resume` | str | 空 | 续训 checkpoint `.pdz` 文件或目录（复制到 `output_dir/checkpoints`） |

## 数据集约定

`--dataset_dir` 为 PaddleSpeech `examples/*/tts3/local/preprocess.sh` 的产物，支持两种布局：

- 含 `dump/` 前缀：`dump/train/norm/metadata.jsonl`、`dump/dev/norm/metadata.jsonl`、`dump/phone_id_map.txt`，
  可选 `dump/speaker_id_map.txt`；
- 不含前缀：`train/norm/metadata.jsonl`、`dev/norm/metadata.jsonl`、`phone_id_map.txt`（或 `train/metadata.jsonl` 等），
  可选 `speaker_id_map.txt`。

多说话人（如 aishell3）需提供 `speaker_id_map.txt`（自动追加 `--speaker-dict`）；单说话人可不提供。

## 训练与微调

- 每次运行渲染覆盖后的配置到 `<output_dir>/run_config.yaml`（覆盖 `max_epoch` / `batch_size` /
  `num_workers` / `optimizer.learning_rate` / `seed`）；
- 微调：`--pretrained_model_dir` 的 checkpoint 复制到 `<output_dir>/checkpoints/`，PaddleSpeech
  Snapshot 扩展按该目录续训（`--resume` 同理）；
- 训练日志/评估指标由 PaddleSpeech `FastSpeech2Evaluator` 每个 epoch 写入输出目录。

## 推理服务

```bash
python server.py --model_dir /data/paddlespeech/output --phones_dict /data/*/phone_id_map.txt \
    --speaker_dict /data/*/speaker_id_map.txt --voc pwgan_aishell3 --port 7860
```

## 构建

```bash
cd job-template && bash job/paddlespeech-train/build.sh
```

PaddleSpeech/PaddlePaddle 安装与模型下载需联网；网络不可达时构建失败属预期（不静默跳过）。

## 测试

```bash
cd job-template && PYTHONPATH=job/paddlespeech-train ../.venv/bin/python -m unittest discover -s job/paddlespeech-train/tests
```
