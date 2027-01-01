# -*- coding: utf-8 -*-
"""最大熵分类算子 launcher：--algorithm 注册表 + --mode train/predict/evaluate

上游库 scikit-learn（BSD-3）：词/ngram 特征模板 + LogisticRegression（最大熵分类器）。
"""
import argparse
import sys
import traceback

from algorithms import ALGORITHMS


def build_parser():
    parser = argparse.ArgumentParser('最大熵分类算子（sklearn 特征模板 + LogisticRegression）')
    parser.add_argument('--algorithm', default='mem', help='算法名（当前注册: mem）')
    parser.add_argument('--mode', default='train', help='train/predict/evaluate')
    parser.add_argument('--train_data', default=None, help='训练数据 CSV')
    parser.add_argument('--test_data', default=None, help='predict/evaluate 输入数据 CSV')
    parser.add_argument('--label', default=None, help='分类标签列名')
    parser.add_argument('--text_col', default='text', help='文本列名')
    parser.add_argument('--max_features', type=int, default=50000, help='词表上限，0 表示不限制')
    parser.add_argument('--ngram_max', type=int, default=2, help='ngram 最大阶数（1 为仅 unigram）')
    parser.add_argument('--C', type=float, default=1.0, help='L2 正则强度的倒数')
    parser.add_argument('--max_iter', type=int, default=1000, help='优化最大迭代次数')
    parser.add_argument('--test_size', type=float, default=0.2, help='留出评估比例，0 表示不划分')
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
