# -*- coding: utf-8 -*-
"""模型压缩算子 launcher：--algorithm 注册表 + --mode train/predict/evaluate

上游库 PyTorch（BSD-3）：torch.nn.utils.prune 幅度剪枝 + torch.ao.quantization 动态量化。
"""
import argparse
import sys
import traceback

from algorithms import ALGORITHMS


def build_parser():
    parser = argparse.ArgumentParser('模型压缩算子（PyTorch 剪枝/动态量化）')
    parser.add_argument('--algorithm', default='prune', help='算法名: prune（L1 幅度剪枝）/ quantize（INT8 动态量化）')
    parser.add_argument('--mode', default='train', help='train/predict/evaluate')
    parser.add_argument('--model_path', default=None, help='原始/待推理模型路径（torch.save 保存的 nn.Module）')
    parser.add_argument('--save_path', default=None, help='压缩后模型输出路径（train/evaluate）')
    parser.add_argument('--test_data', default=None, help='predict/evaluate 输入特征 CSV')
    parser.add_argument('--features', default=None, help='输入特征列，逗号分隔；留空为全部数值列')
    parser.add_argument('--output', default=None, help='predict 结果 CSV 路径')
    parser.add_argument('--metrics_path', default=None, help='训练/评估指标 JSON 输出路径')
    parser.add_argument('--amount', type=float, default=0.3, help='剪枝比例（0<amount<1，按层 L1 幅度剪枝）')
    parser.add_argument('--layers', default='linear', help='剪枝层范围: linear / all（Linear+Conv2d）')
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
