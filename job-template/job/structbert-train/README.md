# structbert-train

基于 ModelScope `nlp-base-trainer` 的 StructBERT 文本分类训练 / 评估 / Gradio 推理算子。

## 上游开源软件

| 能力 | 上游项目 | 许可证 | 集成方式 |
| --- | --- | --- | --- |
| StructBERT 模型与训练器 | [ModelScope](https://github.com/modelscope/modelscope) | Apache-2.0 | `build_trainer(name=Trainers.nlp_base_trainer)` + `TrainingArgs` |
| 基准模型 | `damo/nlp_structbert_backbone_base_std` | Apache-2.0 | `--model_dir` 可替换为自有/其它 ModelScope 模型 |
| 推理界面 | [Gradio](https://github.com/gradio-app/gradio) | Apache-2.0 | `server.py` |

镜像：`$HUBHOST/structbert-train:20270101`（默认 `ccr.ccs.tencentyun.com/cube-studio/structbert-train:20270101`），
工作目录 `/app`，启动命令 `python train.py`。

## 参数

| 参数 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `--model_dir` | str | `damo/nlp_structbert_backbone_base_std` | ModelScope 模型 id 或本地目录 |
| `--train_file` | str | `/mnt/{{creator}}/pipeline/example/structbert/train.csv` | 训练数据（csv/tsv/jsonl/json） |
| `--eval_file` | str | `/mnt/{{creator}}/pipeline/example/structbert/eval.csv` | 评估数据 |
| `--output_dir` | str | `/mnt/{{creator}}/pipeline/example/structbert/output` | ModelScope `work_dir` 与 `metrics.json` |
| `--text_column` | str | `text` | 文本列名 |
| `--label_column` | str | `label` | 标签列名 |
| `--num_labels` | int | `0` | 类别数（0 自动推断；非 0 必须与数据标签数一致） |
| `--max_length` | int | `128` | 最大序列长度 |
| `--epochs` | int | `3` | 训练轮数 |
| `--batch_size` | int | `16` | 单卡 batch size |
| `--learning_rate` | float | `2e-5` | 学习率 |
| `--seed` | int | `42` | 随机种子 |
| `--mode` | enum | `train` | `train` 训练 / `eval` 加载 `output_dir` 模型评估 |
| `--delimiter` | str | `,` | csv 分隔符（支持 `tab` / `\t`） |

## 数据约定

- 表格第一行为表头，至少包含 `--text_column` 与 `--label_column` 两列；标签自动转字符串并按字典序构造 `label2id`；
- 训练至少需要 2 个类别；评估集出现训练未见标签显式报错；
- 训练产出：`output_dir/output/`（ModelScope 导出的推理模型，供 `server.py --model_dir` 使用）与
  `output_dir/metrics.json`（含标签列表、超参、评估指标）。

## 推理服务

```bash
python server.py --model_dir /data/structbert/output/output --port 7860
```

## 构建

```bash
cd job-template && bash job/structbert-train/build.sh
```

ModelScope 依赖与模型下载需联网；网络不可达时构建失败属预期（不静默跳过）。

## 测试

```bash
cd job-template && PYTHONPATH=job/structbert-train ../.venv/bin/python -m unittest discover -s job/structbert-train/tests
```
