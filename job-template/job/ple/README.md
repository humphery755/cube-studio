# PLE 渐进式分层提取多任务模型

基于开源推荐框架 **torch-rechub**（Datawhale，MIT License，https://github.com/datawhalechina/torch-rechub）
的 ple 算子。上游模型实现：`torch_rechub.models.multi_task.PLE`（论文：Progressive Layered Extraction (PLE): A Novel Multi-Task Learning (MTL) Model for Personalized Recommendations (RecSys 2020)）。


## 目录内容

| 文件 | 说明 |
|---|---|
| `launcher.py` | 命令行入口（`--mode train/evaluate/predict`） |
| `spec.py` | 模型注册信息与 CLI 参数到上游构造参数的纯函数映射 |
| `Dockerfile` / `build.sh` | 镜像构建（`pytorch/pytorch:2.6.0-cuda12.4-cudnn9-runtime` + `torch-rechub==1.1.0`） |
| `tests/` | 纯 Python 单测（参数纯函数、argparse 与种子补丁对齐） |
| 公共运行时 | `job-template/job/rec_common/`（特征编码、训练/评估/预测流程） |

## 数据格式

每行一条样本，含多个标签列（`--label_cols`，逗号分隔，任务顺序一致），其余列按 `--sparse_cols`/`--dense_cols` 指定或按 dtype 自动推断。默认所有任务为二分类（指标 AUC），`--task_types` 可指定 regression（指标 MSE）。

## 参数

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `--mode` | enum | `train` | 运行模式：train 训练 / evaluate 评估 / predict 预测（可选：train/evaluate/predict） |
| `--model_name` | enum | `ple` | 本算子对应的模型名称（固定值）（可选：ple） |
| `--dataset_path` | str | `` | CSV 数据文件路径（train/evaluate/predict 均从此读取） |
| `--output_dir` | str | `/mnt/{{creator}}/output/ple` | 模型权重/预处理 schema/指标/预测结果的输出目录 |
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
| `--label_cols` | str | `cvr_label,ctr_label` | 多任务标签列，逗号分隔，顺序即任务顺序 |
| `--sparse_cols` | str | `` | 稀疏特征列，逗号分隔；留空按 dtype 自动推断 |
| `--dense_cols` | str | `` | 稠密特征列，逗号分隔；留空按 dtype 自动推断 |
| `--task_types` | str | `` | 各任务类型，逗号分隔 classification/regression；留空全部为 classification |
| `--n_level` | int | `1` | PLE 的 CGC 提取层数 |
| `--n_expert_specific` | int | `2` | 每个任务的专属专家网络个数 |
| `--n_expert_shared` | int | `1` | 任务共享的专家网络个数 |
| `--tower_dims` | str | `16` | 每个任务塔的隐藏层维度，逗号分隔的正整数 |
| `--activation` | enum | `relu` | 专家与任务塔的激活函数（可选：relu/prelu/dice） |

## 产物与模式

- train：读 `--dataset_path` 按 `--test_size` 划分 train/val/test，写 `output_dir/model_base_<seed>.pth`、`schema.json`（特征编码与模型构造参数）、`metrics.json`（各任务测试集 AUC 或 MSE）。
- evaluate：加载产物，在 `--dataset_path` 上计算各任务指标，写 `metrics.json`。
- predict：加载产物，在 `--dataset_path` 上推理，输出 `output_dir/predictions.csv`（原表 + 每任务一列 `pred_<label>`）。
- 依赖缺失/数据列缺失/标签列缺失等均显式报错并非零退出。

## 示例

```bash
# 训练
python3 launcher.py --mode train --model_name ple \
  --dataset_path /mnt/admin/pipeline/example/rec/ple.csv \
  --output_dir /mnt/admin/output/ple --epochs 10 --batch_size 256

# 评估
python3 launcher.py --mode evaluate --model_name ple \
  --dataset_path /mnt/admin/pipeline/example/rec/ple_test.csv \
  --output_dir /mnt/admin/output/ple

# 预测
python3 launcher.py --mode predict --model_name ple \
  --dataset_path /mnt/admin/pipeline/example/rec/ple_test.csv \
  --output_dir /mnt/admin/output/ple
```

## 镜像构建

在 `job-template/` 目录下执行 `bash job/ple/build.sh`（产物 `$HUBHOST/ple:20270101`，
默认 `ccr.ccs.tencentyun.com/cube-studio`）。
