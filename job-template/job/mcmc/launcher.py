# -*- coding: utf-8 -*-
"""MCMC 贝叶斯线性回归算子 launcher：--algorithm 注册表 + --mode train/predict/evaluate

上游库 emcee（MIT）。数据约定见 README.md。
"""
import argparse
import sys
import traceback

from algorithms import ALGORITHMS


def build_parser():
    parser = argparse.ArgumentParser('MCMC 贝叶斯线性回归算子（emcee 采样/预测/评估）')
    parser.add_argument('--algorithm', default='mcmc', help='算法名（当前注册: mcmc）')
    parser.add_argument('--mode', default='train', help='train/predict/evaluate')
    parser.add_argument('--train_data', default=None, help='训练数据 CSV')
    parser.add_argument('--test_data', default=None, help='predict/evaluate 输入数据 CSV')
    parser.add_argument('--label', default=None, help='连续目标列名')
    parser.add_argument('--features', default=None, help='特征列，逗号分隔；留空为除 label 外全部数值列')
    parser.add_argument('--n_walkers', type=int, default=32, help='emcee 采样 walker 数（至少 2*(特征数+2)）')
    parser.add_argument('--n_steps', type=int, default=200, help='总采样步数')
    parser.add_argument('--n_burn_in', type=int, default=50, help='burn-in 步数')
    parser.add_argument('--prior_std', type=float, default=10.0, help='系数/截距高斯先验标准差')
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
