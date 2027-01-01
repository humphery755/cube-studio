"""DTower 双塔召回模型（上游 DSSM 实现） —— 算子命令行入口（torch-rechub 上游实现封装）。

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
    parser = argparse.ArgumentParser('DTower 双塔召回模型（上游 DSSM 实现）（基于 torch-rechub）')
    parser.add_argument('--mode', type=str, choices=['train', 'evaluate', 'predict'], default='train', help='运行模式：train 训练 / evaluate 评估 / predict 预测')
    parser.add_argument('--model_name', type=str, choices=['dtower'], default='dtower', help='本算子对应的模型名称（固定值）')
    parser.add_argument('--dataset_path', type=str, default='', help='CSV 数据文件路径（train/evaluate/predict 均从此读取）')
    parser.add_argument('--output_dir', type=str, default='/mnt/{{creator}}/output/dtower', help='模型权重/预处理 schema/指标/预测结果的输出目录')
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
    parser.add_argument('--user_id_col', type=str, default='user_id', help='用户标识列名')
    parser.add_argument('--item_id_col', type=str, default='item_id', help='物品标识列名（也是正样本列）')
    parser.add_argument('--history_col', type=str, default='history', help='用户历史行为序列列（JSON 数组、竖线或逗号分隔的物品 id）')
    parser.add_argument('--seq_max_len', type=int, default=50, help='历史序列 padding/截断后的最大长度')
    parser.add_argument('--temperature', type=float, default=0.02, help='相似度 logits 的温度系数')
    parser.add_argument('--match_mode', type=str, choices=['pointwise', 'listwise'], default='pointwise', help='pointwise（正负样本二分类）或 listwise（正样本+负采样列表 softmax）')
    parser.add_argument('--num_negatives', type=int, default=3, help='每条正样本采样的负样本数')
    parser.add_argument('--in_batch_neg', action='store_true', default=False, help='启用批内负采样（正样本对 + 批内其他样本作负样本）')
    parser.add_argument('--top_k', type=int, default=10, help='评估与预测输出的 TopK 召回数量')
    parser.add_argument('--activation', type=str, choices=['relu', 'prelu', 'dice'], default='prelu', help='用户塔与物品塔 MLP 激活函数')
    parser.add_argument('--without_history', action='store_true', default=False, help='仅用 user_id/item_id 训练双塔，忽略历史序列列')
    return parser


def main(argv=None):
    return run_main(argv, build_parser, spec)


if __name__ == '__main__':
    sys.exit(main())
