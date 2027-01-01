# -*- coding: utf-8 -*-
"""CRF 序列标注算子 launcher：--algorithm 注册表 + --mode train/predict/evaluate

上游库 sklearn-crfsuite（MIT）。数据约定见 README.md。
"""
import argparse
import sys
import traceback

from algorithms import ALGORITHMS


def str2bool(value):
    if isinstance(value, bool):
        return value
    if str(value).lower() in ('true', '1', 'yes', 'y'):
        return True
    if str(value).lower() in ('false', '0', 'no', 'n'):
        return False
    raise argparse.ArgumentTypeError('布尔参数只接受 true/false，当前: %s' % value)


def build_parser():
    parser = argparse.ArgumentParser('CRF 序列标注算子（训练/预测/评估）')
    parser.add_argument('--algorithm', default='crf', help='算法名（当前注册: crf）')
    parser.add_argument('--mode', default='train', help='train/predict/evaluate')
    parser.add_argument('--train_data', default=None, help='训练数据 CSV（含分组列、特征列、标签列）')
    parser.add_argument('--test_data', default=None, help='predict/evaluate 输入数据 CSV')
    parser.add_argument('--label', default=None, help='标签列名')
    parser.add_argument('--features', default=None, help='观测特征列，逗号分隔；留空为除分组列与标签列外全部列')
    parser.add_argument('--group_col', default='sequence_id', help='序列分组列名')
    parser.add_argument('--model_path', default=None, help='模型 bundle 路径（joblib）')
    parser.add_argument('--output', default=None, help='predict 结果 CSV 路径')
    parser.add_argument('--metrics_path', default=None, help='训练/评估指标 JSON 输出路径')
    parser.add_argument('--trainer', default='lbfgs', help='CRF 训练算法: lbfgs/l2sgd/ap/pa')
    parser.add_argument('--c1', type=float, default=0.1, help='L1 正则系数')
    parser.add_argument('--c2', type=float, default=0.1, help='L2 正则系数')
    parser.add_argument('--max_iterations', type=int, default=100, help='最大迭代次数')
    parser.add_argument('--all_possible_transitions', type=str2bool, nargs='?', const=True, default=False,
                        help='是否纳入所有可能的状态转移')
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
