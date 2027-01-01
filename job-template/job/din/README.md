# DIN 深度兴趣网络

基于开源推荐框架 **torch-rechub**（Datawhale，MIT License，https://github.com/datawhalechina/torch-rechub）
的 din 算子。上游模型实现：`torch_rechub.models.ranking.DIN`（论文：Deep Interest Network for Click-Through Rate Prediction (KDD 2018)）。


## 目录内容

| 文件 | 说明 |
|---|---|
| `launcher.py` | 命令行入口（`--mode train/evaluate/predict`） |
| `spec.py` | 模型注册信息与 CLI 参数到上游构造参数的纯函数映射 |
| `Dockerfile` / `build.sh` | 镜像构建（`pytorch/pytorch:2.6.0-cuda12.4-cudnn9-runtime` + `torch-rechub==1.1.0`） |
| `tests/` | 纯 Python 单测（参数纯函数、argparse 与种子补丁对齐） |
| 公共运行时 | `job-template/job/rec_common/`（特征编码、训练/评估/预测流程） |

## 数据格式

每行一条点击样本，含二分类标签列（`--label`）、行为序列列（`--history_col`）与目标物品列（`--target_col`），其余列作为用户画像/上下文特征（可显式指定 `--sparse_cols`/`--dense_cols`）。

## 参数

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `--mode` | enum | `train` | 运行模式：train 训练 / evaluate 评估 / predict 预测（可选：train/evaluate/predict） |
| `--model_name` | enum | `din` | 本算子对应的模型名称（固定值）（可选：din） |
| `--dataset_path` | str | `` | CSV 数据文件路径（train/evaluate/predict 均从此读取） |
| `--output_dir` | str | `/mnt/{{creator}}/output/din` | 模型权重/预处理 schema/指标/预测结果的输出目录 |
| `--epochs` | int | `10` | 训练 epoch 数 |
| `--batch_size` | int | `256` | 每个 batch 的样本数 |
| `--learning_rate` | float | `0.001` | 优化器学习率 |
| `--weight_decay` | float | `1e-05` | 优化器 weight decay |
| `--embedding_dim` | int | `16` | 稀疏特征/物品特征的 embedding 维度 |
| `--hidden_dims` | str | `128,64` | MLP 隐藏层维度，逗号分隔的正整数 |
| `--dropout` | float | `0.1` | MLP 隐藏层 dropout 比例 |
| `--device` | str | `cpu` | cpu 或 cuda:0 等单卡设备字符串 |
| `--seed` | int | `2022` | 数据划分与参数初始化的随机种子 |
| `--test_size` | float | `0.2` | 留出测试集比例，取值 (0,1) |
| `--patience` | int | `10` | 验证指标连续未提升的 epoch 数上限 |
| `--label` | str | `label` | 二分类标签列（0/1） |
| `--sparse_cols` | str | `` | 稀疏特征列，逗号分隔；留空时与 --dense_cols 一起按 dtype 自动推断 |
| `--dense_cols` | str | `` | 稠密特征列，逗号分隔；留空时与 --sparse_cols 一起按 dtype 自动推断 |
| `--activation` | enum | `relu` | MLP 激活函数（可选：relu/prelu/dice） |
| `--history_col` | str | `history` | 用户历史行为序列列（JSON 数组、竖线或逗号分隔的物品 id） |
| `--target_col` | str | `item_id` | 待预估的目标物品 id 列（与历史序列共享 embedding 词表） |
| `--seq_max_len` | int | `50` | 历史序列 padding/截断后的最大长度 |
| `--attention_dims` | str | `36` | ActivationUnit 的 MLP 隐藏层维度，逗号分隔的正整数 |
| `--attention_activation` | enum | `relu` | ActivationUnit 的激活函数（可选：relu/prelu/dice） |
| `--attention_use_softmax` | bool | `false` | ActivationUnit 是否对注意力权重做 softmax 归一化 |

## 产物与模式

- train：读 `--dataset_path` 按 `--test_size` 划分 train/val/test，训练后写 `output_dir/model.pth`、`schema.json`（特征编码与模型构造参数）、`metrics.json`（测试集 AUC）。
- evaluate：加载 `schema.json` 与 `model.pth`，在 `--dataset_path` 上计算 AUC 与 logloss，写 `metrics.json`。
- predict：加载产物，在 `--dataset_path` 上推理，输出 `output_dir/predictions.csv`（原表 + `prediction` 列）。
- 依赖缺失/数据列缺失/标签非 0-1 等均显式报错并非零退出。

## 示例

```bash
# 训练
python3 launcher.py --mode train --model_name din \
  --dataset_path /mnt/admin/pipeline/example/rec/din.csv \
  --output_dir /mnt/admin/output/din --epochs 10 --batch_size 256

# 评估
python3 launcher.py --mode evaluate --model_name din \
  --dataset_path /mnt/admin/pipeline/example/rec/din_test.csv \
  --output_dir /mnt/admin/output/din

# 预测
python3 launcher.py --mode predict --model_name din \
  --dataset_path /mnt/admin/pipeline/example/rec/din_test.csv \
  --output_dir /mnt/admin/output/din
```

## 镜像构建

在 `job-template/` 目录下执行 `bash job/din/build.sh`（产物 `$HUBHOST/din:20270101`，
默认 `ccr.ccs.tencentyun.com/cube-studio`）。
