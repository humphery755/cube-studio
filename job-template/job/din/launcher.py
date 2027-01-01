"""DIN 深度兴趣网络 —— 算子命令行入口（torch-rechub 上游实现封装）。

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
    parser = argparse.ArgumentParser('DIN 深度兴趣网络（基于 torch-rechub）')
    parser.add_argument('--mode', type=str, choices=['train', 'evaluate', 'predict'], default='train', help='运行模式：train 训练 / evaluate 评估 / predict 预测')
    parser.add_argument('--model_name', type=str, choices=['din'], default='din', help='本算子对应的模型名称（固定值）')
    parser.add_argument('--dataset_path', type=str, default='', help='CSV 数据文件路径（train/evaluate/predict 均从此读取）')
    parser.add_argument('--output_dir', type=str, default='/mnt/{{creator}}/output/din', help='模型权重/预处理 schema/指标/预测结果的输出目录')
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
    parser.add_argument('--label', type=str, default='label', help='二分类标签列（0/1）')
    parser.add_argument('--sparse_cols', type=str, default='', help='稀疏特征列，逗号分隔；留空时与 --dense_cols 一起按 dtype 自动推断')
    parser.add_argument('--dense_cols', type=str, default='', help='稠密特征列，逗号分隔；留空时与 --sparse_cols 一起按 dtype 自动推断')
    parser.add_argument('--activation', type=str, choices=['relu', 'prelu', 'dice'], default='relu', help='MLP 激活函数')
    parser.add_argument('--history_col', type=str, default='history', help='用户历史行为序列列（JSON 数组、竖线或逗号分隔的物品 id）')
    parser.add_argument('--target_col', type=str, default='item_id', help='待预估的目标物品 id 列（与历史序列共享 embedding 词表）')
    parser.add_argument('--seq_max_len', type=int, default=50, help='历史序列 padding/截断后的最大长度')
    parser.add_argument('--attention_dims', type=str, default='36', help='ActivationUnit 的 MLP 隐藏层维度，逗号分隔的正整数')
    parser.add_argument('--attention_activation', type=str, choices=['relu', 'prelu', 'dice'], default='relu', help='ActivationUnit 的激活函数')
    parser.add_argument('--attention_use_softmax', action='store_true', default=False, help='ActivationUnit 是否对注意力权重做 softmax 归一化')
    return parser


def main(argv=None):
    return run_main(argv, build_parser, spec)


if __name__ == '__main__':
    sys.exit(main())
