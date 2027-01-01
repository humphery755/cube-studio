# DTower 双塔召回模型（上游 DSSM 实现）

基于开源推荐框架 **torch-rechub**（Datawhale，MIT License，https://github.com/datawhalechina/torch-rechub）
的 dtower 算子。上游模型实现：`torch_rechub.models.matching.DSSM`（论文：Learning Deep Structured Semantic Models for Web Search using Clickthrough Data (CIKM 2013)）。

> 说明：torch-rechub 未提供名为 DTower 的同名模型，本目录采用上游最接近的双塔召回实现 `DSSM`（user tower / item tower，余弦相似度打分），语义对应推荐系统的通用双塔（D-Tower）召回结构。


## 目录内容

| 文件 | 说明 |
|---|---|
| `launcher.py` | 命令行入口（`--mode train/evaluate/predict`） |
| `spec.py` | 模型注册信息与 CLI 参数到上游构造参数的纯函数映射 |
| `Dockerfile` / `build.sh` | 镜像构建（`pytorch/pytorch:2.6.0-cuda12.4-cudnn9-runtime` + `torch-rechub==1.1.0`） |
| `tests/` | 纯 Python 单测（参数纯函数、argparse 与种子补丁对齐） |
| 公共运行时 | `job-template/job/rec_common/`（特征编码、训练/评估/预测流程） |

## 数据格式

每行一条用户-正样本物品交互记录，含 `--user_id_col`、`--item_id_col`，默认还使用历史序列列 `--history_col`（可用 `--without_history` 关闭）。默认 pointwise（正样本 + 离线负采样），也可启用 `--in_batch_neg` 用批内负样本全批量交叉熵训练。

## 参数

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `--mode` | enum | `train` | 运行模式：train 训练 / evaluate 评估 / predict 预测（可选：train/evaluate/predict） |
| `--model_name` | enum | `dtower` | 本算子对应的模型名称（固定值）（可选：dtower） |
| `--dataset_path` | str | `` | CSV 数据文件路径（train/evaluate/predict 均从此读取） |
| `--output_dir` | str | `/mnt/{{creator}}/output/dtower` | 模型权重/预处理 schema/指标/预测结果的输出目录 |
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
| `--user_id_col` | str | `user_id` | 用户标识列名 |
| `--item_id_col` | str | `item_id` | 物品标识列名（也是正样本列） |
| `--history_col` | str | `history` | 用户历史行为序列列（JSON 数组、竖线或逗号分隔的物品 id） |
| `--seq_max_len` | int | `50` | 历史序列 padding/截断后的最大长度 |
| `--temperature` | float | `0.02` | 相似度 logits 的温度系数 |
| `--match_mode` | enum | `pointwise` | pointwise（正负样本二分类）或 listwise（正样本+负采样列表 softmax）（可选：pointwise/listwise） |
| `--num_negatives` | int | `3` | 每条正样本采样的负样本数 |
| `--in_batch_neg` | bool | `false` | 启用批内负采样（正样本对 + 批内其他样本作负样本） |
| `--top_k` | int | `10` | 评估与预测输出的 TopK 召回数量 |
| `--activation` | enum | `prelu` | 用户塔与物品塔 MLP 激活函数（可选：relu/prelu/dice） |
| `--without_history` | bool | `false` | 仅用 user_id/item_id 训练双塔，忽略历史序列列 |

## 产物与模式

- train：读 `--dataset_path` 按 `--test_size` 划分 train/test，写 `output_dir/model.pth`、`schema.json`（id 词表与模型构造参数）、`metrics.json`（测试集 HitRate@K / MRR）。
- evaluate：加载产物，在 `--dataset_path` 全部样本上以双塔/多兴趣向量检索计算 HitRate@K 与 MRR，写 `metrics.json`。
- predict：加载产物，为 `--dataset_path` 每行查询输出 TopK 召回，写 `output_dir/predictions.csv`（列：user_id, rank, item_id, score）。
- 历史序列列支持 JSON 数组（如 `[1,2,3]`）、竖线（`1|2|3`）或逗号（`1,2,3`）分隔的物品 id。
- 依赖缺失/数据列缺失/词表过小等均显式报错并非零退出。

## 示例

```bash
# 训练
python3 launcher.py --mode train --model_name dtower \
  --dataset_path /mnt/admin/pipeline/example/rec/dtower.csv \
  --output_dir /mnt/admin/output/dtower --epochs 10 --batch_size 256

# 评估
python3 launcher.py --mode evaluate --model_name dtower \
  --dataset_path /mnt/admin/pipeline/example/rec/dtower_test.csv \
  --output_dir /mnt/admin/output/dtower

# 预测
python3 launcher.py --mode predict --model_name dtower \
  --dataset_path /mnt/admin/pipeline/example/rec/dtower_test.csv \
  --output_dir /mnt/admin/output/dtower
```

## 镜像构建

在 `job-template/` 目录下执行 `bash job/dtower/build.sh`（产物 `$HUBHOST/dtower:20270101`，
默认 `ccr.ccs.tencentyun.com/cube-studio`）。
