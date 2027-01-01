# ESMM 全空间多任务模型

基于开源推荐框架 **torch-rechub**（Datawhale，MIT License，https://github.com/datawhalechina/torch-rechub）
的 esmm 算子。上游模型实现：`torch_rechub.models.multi_task.ESMM`（论文：Entire Space Multi-Task Model: An Effective Approach for Estimating Post-Click Conversion Rate (SIGIR 2018)）。


## 目录内容

| 文件 | 说明 |
|---|---|
| `launcher.py` | 命令行入口（`--mode train/evaluate/predict`） |
| `spec.py` | 模型注册信息与 CLI 参数到上游构造参数的纯函数映射 |
| `Dockerfile` / `build.sh` | 镜像构建（`pytorch/pytorch:2.6.0-cuda12.4-cudnn9-runtime` + `torch-rechub==1.1.0`） |
| `tests/` | 纯 Python 单测（参数纯函数、argparse 与种子补丁对齐） |
| 公共运行时 | `job-template/job/rec_common/`（特征编码、训练/评估/预测流程） |

## 数据格式

每行一条曝光样本，必须含 3 个标签列（`--label_cols` 默认 `cvr_label,ctr_label,ctcvr_label`，顺序固定为 cvr/ctr/ctcvr，通常 ctcvr = cvr × ctr），仅支持稀疏特征（`--sparse_cols` 或自动推断）；`--user_cols`/`--item_cols` 划分用户侧与物品侧稠密词表特征，未指定时按稀疏特征顺序对半切分。

## 参数

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `--mode` | enum | `train` | 运行模式：train 训练 / evaluate 评估 / predict 预测（可选：train/evaluate/predict） |
| `--model_name` | enum | `esmm` | 本算子对应的模型名称（固定值）（可选：esmm） |
| `--dataset_path` | str | `` | CSV 数据文件路径（train/evaluate/predict 均从此读取） |
| `--output_dir` | str | `/mnt/{{creator}}/output/esmm` | 模型权重/预处理 schema/指标/预测结果的输出目录 |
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
| `--label_cols` | str | `cvr_label,ctr_label,ctcvr_label` | 多任务标签列，逗号分隔，顺序即任务顺序 |
| `--sparse_cols` | str | `` | 稀疏特征列，逗号分隔；留空按 dtype 自动推断 |
| `--dense_cols` | str | `` | 稠密特征列，逗号分隔；留空按 dtype 自动推断 |
| `--task_types` | str | `` | 各任务类型，逗号分隔 classification/regression；留空全部为 classification |
| `--user_cols` | str | `` | ESMM 用户塔使用的稀疏特征列，逗号分隔；与 --item_cols 均留空时按稀疏列对半切分 |
| `--item_cols` | str | `` | ESMM 物品塔使用的稀疏特征列，逗号分隔；与 --user_cols 均留空时按稀疏列对半切分 |
| `--tower_dims` | str | `16,8` | CVR/CTR 任务塔的隐藏层维度，逗号分隔的正整数 |
| `--activation` | enum | `relu` | 任务塔的激活函数（可选：relu/prelu/dice） |

## 产物与模式

- train：读 `--dataset_path` 按 `--test_size` 划分 train/val/test，写 `output_dir/model_base_<seed>.pth`、`schema.json`（特征编码与模型构造参数）、`metrics.json`（各任务测试集 AUC 或 MSE）。
- evaluate：加载产物，在 `--dataset_path` 上计算各任务指标，写 `metrics.json`。
- predict：加载产物，在 `--dataset_path` 上推理，输出 `output_dir/predictions.csv`（原表 + 每任务一列 `pred_<label>`）。
- 依赖缺失/数据列缺失/标签列缺失等均显式报错并非零退出。

## 示例

```bash
# 训练
python3 launcher.py --mode train --model_name esmm \
  --dataset_path /mnt/admin/pipeline/example/rec/esmm.csv \
  --output_dir /mnt/admin/output/esmm --epochs 10 --batch_size 256

# 评估
python3 launcher.py --mode evaluate --model_name esmm \
  --dataset_path /mnt/admin/pipeline/example/rec/esmm_test.csv \
  --output_dir /mnt/admin/output/esmm

# 预测
python3 launcher.py --mode predict --model_name esmm \
  --dataset_path /mnt/admin/pipeline/example/rec/esmm_test.csv \
  --output_dir /mnt/admin/output/esmm
```

## 镜像构建

在 `job-template/` 目录下执行 `bash job/esmm/build.sh`（产物 `$HUBHOST/esmm:20270101`，
默认 `ccr.ccs.tencentyun.com/cube-studio`）。
