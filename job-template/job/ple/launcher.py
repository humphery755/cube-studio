"""PLE 渐进式分层提取多任务模型 —— 算子命令行入口（torch-rechub 上游实现封装）。

模式：train 训练并保存 model.pth + schema.json + metrics.json；
      evaluate 加载产物在给定数据上计算指标；predict 输出 predictions.csv。
"""
import argparse
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_JOB_ROOT = os.path.dirname(_HERE)
for _path in (_JOB_ROOT, _HERE):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import spec
from rec_common.runner import main as run_main


def build_parser():
    parser = argparse.ArgumentParser('PLE 渐进式分层提取多任务模型（基于 torch-rechub）')
    parser.add_argument('--mode', type=str, choices=['train', 'evaluate', 'predict'], default='train', help='运行模式：train 训练 / evaluate 评估 / predict 预测')
    parser.add_argument('--model_name', type=str, choices=['ple'], default='ple', help='本算子对应的模型名称（固定值）')
    parser.add_argument('--dataset_path', type=str, default='', help='CSV 数据文件路径（train/evaluate/predict 均从此读取）')
    parser.add_argument('--output_dir', type=str, default='/mnt/{{creator}}/output/ple', help='模型权重/预处理 schema/指标/预测结果的输出目录')
    parser.add_argument('--epochs', type=int, default=10, help='训练 epoch 数')
    parser.add_argument('--batch_size', type=int, default=256, help='每个 batch 的样本数')
    parser.add_argument('--learning_rate', type=float, default=0.001, help='优化器学习率')
    parser.add_argument('--weight_decay', type=float, default=1e-05, help='优化器 weight decay')
    parser.add_argument('--embedding_dim', type=int, default=16, help='稀疏特征/物品特征的 embedding 维度')
    parser.add_argument('--hidden_dims', type=str, default='128,64', help='MLP 隐藏层维度，逗号分隔的正整数')
    parser.add_argument('--dropout', type=float, default=0.1, help='MLP 隐藏层 dropout 比例')
    parser.add_argument('--device', type=str, default='cpu', help='cpu 或 cuda:0 等单卡设备字符串')
    parser.add_argument('--seed', type=int, default=2022, help='数据划分与参数初始化的随机种子')
    parser.add_argument('--test_size', type=float, default=0.2, help='留出测试集比例，取值 (0,1)')
    parser.add_argument('--patience', type=int, default=10, help='验证指标连续未提升的 epoch 数上限')
    parser.add_argument('--label_cols', type=str, default='cvr_label,ctr_label', help='多任务标签列，逗号分隔，顺序即任务顺序')
    parser.add_argument('--sparse_cols', type=str, default='', help='稀疏特征列，逗号分隔；留空按 dtype 自动推断')
    parser.add_argument('--dense_cols', type=str, default='', help='稠密特征列，逗号分隔；留空按 dtype 自动推断')
    parser.add_argument('--task_types', type=str, default='', help='各任务类型，逗号分隔 classification/regression；留空全部为 classification')
    parser.add_argument('--n_level', type=int, default=1, help='PLE 的 CGC 提取层数')
    parser.add_argument('--n_expert_specific', type=int, default=2, help='每个任务的专属专家网络个数')
    parser.add_argument('--n_expert_shared', type=int, default=1, help='任务共享的专家网络个数')
    parser.add_argument('--tower_dims', type=str, default='16', help='每个任务塔的隐藏层维度，逗号分隔的正整数')
    parser.add_argument('--activation', type=str, choices=['relu', 'prelu', 'dice'], default='relu', help='专家与任务塔的激活函数')
    return parser


def main(argv=None):
    return run_main(argv, build_parser, spec)


if __name__ == '__main__':
    sys.exit(main())
