# -*- coding: utf-8 -*-
"""特征工程算子 launcher：--algorithm 注册表 + --mode train/predict/evaluate

上游库 scikit-learn + feature-engine（BSD-3）。数据约定见 README.md。
"""
import argparse
import sys
import traceback

from algorithms import ALGORITHMS


def build_parser():
    parser = argparse.ArgumentParser('特征工程变换算子（缺失填充/编码/缩放/异常值/离散化）')
    parser.add_argument('--algorithm', default='impute', help='算法名: impute/encode/scale/outlier/discretize')
    parser.add_argument('--mode', default='train', help='train/predict/evaluate')
    parser.add_argument('--train_data', default=None, help='训练数据 CSV')
    parser.add_argument('--test_data', default=None, help='predict/evaluate 输入数据 CSV')
    parser.add_argument('--features', default=None, help='参与变换的特征列，逗号分隔；留空为全部列')
    parser.add_argument('--strategy', default='mean', help='impute 策略: mean/median/most_frequent/constant')
    parser.add_argument('--fill_value', default='', help='impute 策略为 constant 时的填充值')
    parser.add_argument('--capping_method', default='quantiles', help='outlier 截断方法: quantiles/gaussian/iqr')
    parser.add_argument('--fold', type=float, default=0.05, help='outlier 截断阈值（quantiles 为分位比例）')
    parser.add_argument('--tail', default='both', help='outlier 截断尾部: both/left/right')
    parser.add_argument('--q', type=int, default=10, help='discretize 等频分箱数')
    parser.add_argument('--model_path', default=None, help='模型 bundle 路径（joblib）')
    parser.add_argument('--output', default=None, help='变换结果 CSV 路径（train/predict）')
    parser.add_argument('--metrics_path', default=None, help='训练/评估指标 JSON 输出路径')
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
