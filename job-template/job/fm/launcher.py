# -*- coding: utf-8 -*-
"""因子分解机推荐算子 launcher：--algorithm 注册表 + --mode train/predict/evaluate

上游库 lightfm（Apache-2.0）。数据约定见 README.md。
"""
import argparse
import sys
import traceback

from algorithms import ALGORITHMS


def build_parser():
    parser = argparse.ArgumentParser('因子分解机推荐算子（LightFM 训练/预测/评估）')
    parser.add_argument('--algorithm', default='fm', help='算法名（当前注册: fm）')
    parser.add_argument('--mode', default='train', help='train/predict/evaluate')
    parser.add_argument('--train_data', default=None, help='训练数据 CSV（user/item 及可选评分列）')
    parser.add_argument('--test_data', default=None, help='predict/evaluate 输入数据 CSV')
    parser.add_argument('--features', default=None, help='item 特征列，逗号分隔；留空为除 item 列外全部列')
    parser.add_argument('--user_col', default='user', help='用户列名')
    parser.add_argument('--item_col', default='item', help='物品列名')
    parser.add_argument('--rating_col', default='rating', help='评分/交互权重列名；留空表示隐式反馈（权重 1）')
    parser.add_argument('--item_features', default=None, help='item 特征数据 CSV（含 item 列与特征列）')
    parser.add_argument('--loss', default='warp', help='损失函数: warp/bpr/logistic/bbox')
    parser.add_argument('--no_components', type=int, default=10, help='隐向量维度')
    parser.add_argument('--epochs', type=int, default=10, help='训练轮数')
    parser.add_argument('--learning_rate', type=float, default=0.05, help='学习率')
    parser.add_argument('--user_alpha', type=float, default=1e-6, help='用户 L2 正则')
    parser.add_argument('--item_alpha', type=float, default=1e-6, help='物品 L2 正则')
    parser.add_argument('--model_path', default=None, help='模型 bundle 路径（joblib）')
    parser.add_argument('--output', default=None, help='predict 结果 CSV 路径')
    parser.add_argument('--metrics_path', default=None, help='训练/评估指标 JSON 输出路径')
    parser.add_argument('--random_state', type=int, default=42, help='随机种子')
    return parser


def dispatch(args, registry=None):
    """按 --algorithm/--mode 分发到算法处理器；registry 可注入用于单测"""
    registry = ALGORITHMS if registry is None else registry
    if args.mode not in ('train', 'predict', 'evaluate'):
        raise ValueError('不支持的 --mode: %s（当前支持 train/predict/evaluate）' % args.mode)
    spec = registry.get(args.algorithm)
    if spec is None:
        raise ValueError('未知算法: %s（已注册: %s）' % (args.algorithm, ','.join(sorted(registry))))
    handler = getattr(spec, args.mode)
    if handler is None:
        raise ValueError('算法 %s 不支持 --mode %s' % (args.algorithm, args.mode))
    return handler(args)


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        dispatch(args)
    except Exception as e:
        # 失败必须可见：完整栈 + 非零退出码，不吞异常
        traceback.print_exc()
        print('算子执行失败: %s' % e, file=sys.stderr)
        return 1
    print('算法 %s（%s）执行完成' % (args.algorithm, args.mode))
    return 0


if __name__ == '__main__':
    sys.exit(main())
