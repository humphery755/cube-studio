# -*- coding: utf-8 -*-
"""大模型结构化剪枝入口（start.py）。

上游项目：horseee/LLM-Pruner（MIT，入口 hf_prune.py）。本脚本只做平台参数到
LLM-Pruner CLI 的映射与执行，不实现剪枝算法（Taylor/L1/L2 重要性判定与
block/channel/layer 结构化剪枝均由上游完成）。
"""
import argparse
import os
import subprocess
import sys

PRUNER_TYPES = ['random', 'l1', 'l2', 'taylor']
PRUNE_MODES = ['block_wise', 'channel_wise', 'layer_wise']
GROUPING_STRATEGIES = ['sum', 'mean', 'max', 'prod', 'first']
TAYLOR_MODES = ['vectorize', 'param_second', 'param_first', 'param_mix']


def str2bool(value):
    if isinstance(value, bool):
        return value
    lowered = str(value).strip().lower()
    if lowered in ('true', '1', 'yes', 'y', 'on'):
        return True
    if lowered in ('false', '0', 'no', 'n', 'off'):
        return False
    raise argparse.ArgumentTypeError('无法解析布尔值: %r' % value)


def build_parser():
    parser = argparse.ArgumentParser(description='LLM-Pruner 大模型结构化剪枝')
    parser.add_argument('--base_model', type=str, default='', help='待剪枝模型路径')
    parser.add_argument('--output_path', type=str, default='/mnt/output', help='日志+模型输出目录')
    parser.add_argument('--pruning_ratio', type=float, default=0.25, help='剪掉比例 0-1')
    parser.add_argument('--pruner_type', type=str, default='taylor', choices=PRUNER_TYPES)
    parser.add_argument('--prune_mode', type=str, default='block_wise', choices=PRUNE_MODES)
    parser.add_argument('--layer', type=int, default=12, help='layer_wise 模式保留前 n 层')
    parser.add_argument('--block_attention_layer_start', type=int, default=4)
    parser.add_argument('--block_attention_layer_end', type=int, default=11)
    parser.add_argument('--block_mlp_layer_start', type=int, default=4)
    parser.add_argument('--block_mlp_layer_end', type=int, default=11)
    parser.add_argument('--iterative_steps', type=int, default=1, help='迭代剪枝步数')
    parser.add_argument('--global_pruning', type=str2bool, default=False, help='跨层统一比较')
    parser.add_argument('--grouping_strategy', type=str, default='sum', choices=GROUPING_STRATEGIES)
    parser.add_argument('--taylor', type=str, default='param_first', choices=TAYLOR_MODES)
    parser.add_argument('--num_examples', type=int, default=1, help='计算梯度样本数')
    return parser


def llama_pruner_dir():
    return os.environ.get('LLM_PRUNER_DIR', '/opt/LLM-Pruner')


def build_prune_command(args):
    """构造 LLM-Pruner hf_prune.py 调用命令。"""
    if not args.base_model:
        raise ValueError('--base_model 不能为空')
    if not (0 < args.pruning_ratio < 1):
        raise ValueError('--pruning_ratio 必须在 0 与 1 之间，当前 %s' % args.pruning_ratio)
    script = os.path.join(llama_pruner_dir(), 'hf_prune.py')
    cmd = [
        sys.executable, script,
        '--base_model', args.base_model,
        '--save_ckpt_log_name', 'pruned_model',
        '--pruning_ratio', str(args.pruning_ratio),
        '--pruner_type', args.pruner_type,
        '--layer', str(args.layer),
        '--block_attention_layer_start', str(args.block_attention_layer_start),
        '--block_attention_layer_end', str(args.block_attention_layer_end),
        '--block_mlp_layer_start', str(args.block_mlp_layer_start),
        '--block_mlp_layer_end', str(args.block_mlp_layer_end),
        '--iterative_steps', str(args.iterative_steps),
        '--grouping_strategy', args.grouping_strategy,
        '--taylor', args.taylor,
        '--num_examples', str(args.num_examples),
        '--save_model',
    ]
    mode_flag = {
        'block_wise': '--block_wise',
        'channel_wise': '--channel_wise',
        'layer_wise': '--layer_wise',
    }[args.prune_mode]
    cmd.append(mode_flag)
    if args.global_pruning:
        cmd.append('--global_pruning')
    return cmd


def main(argv=None):
    args = build_parser().parse_args(argv)
    os.makedirs(args.output_path, exist_ok=True)
    cmd = build_prune_command(args)
    print('run LLM-Pruner: %s (cwd=%s)' % (' '.join(cmd), args.output_path), flush=True)
    subprocess.run(cmd, cwd=args.output_path, check=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
