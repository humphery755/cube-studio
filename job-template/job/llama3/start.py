# -*- coding: utf-8 -*-
"""Meta torchtune Llama3 LoRA 微调入口（start.py）。

上游项目：pytorch/torchtune（BSD-3-Clause）。通过 `tune run <recipe> --config <config>`
调用 torchtune 官方 recipe，并把平台表单参数翻译为 torchtune 配置覆盖项（key=value）。
"""
import argparse
import os
import subprocess
import sys

DEFAULT_CONFIGS = {
    'lora_finetune_single_device': 'llama3/8B_lora_single_device',
    'lora_finetune_distributed': 'llama3/8B_lora_distributed',
    'full_finetune_single_device': 'llama3/8B_full_single_device',
}
RECIPES = list(DEFAULT_CONFIGS.keys())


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
    parser = argparse.ArgumentParser(description='torchtune Llama3 微调')
    parser.add_argument('--recipe', type=str, default='lora_finetune_single_device', choices=RECIPES)
    parser.add_argument('--config_name', type=str, default='',
                        help='torchtune 内置配置名；为空时按 recipe 取默认 llama3 配置')
    parser.add_argument('--checkpoint_dir', type=str, default='', help='Llama3 权重目录')
    parser.add_argument('--tokenizer_path', type=str, default='', help='tokenizer.model 路径')
    parser.add_argument('--output_dir', type=str, default='/mnt/output', help='输出目录')
    parser.add_argument('--dataset_source', type=str, default='', help='训练数据文件/目录')
    parser.add_argument('--dataset_split', type=str, default='train')
    parser.add_argument('--dataset_conversation_column', type=str, default='messages')
    parser.add_argument('--epochs', type=int, default=1)
    parser.add_argument('--batch_size', type=int, default=2)
    parser.add_argument('--gradient_accumulation_steps', type=int, default=1)
    parser.add_argument('--learning_rate', type=float, default=2e-4)
    parser.add_argument('--max_steps', type=int, default=0, help='最大步数（0 不限制）')
    parser.add_argument('--lora_rank', type=int, default=8)
    parser.add_argument('--lora_alpha', type=int, default=16)
    parser.add_argument('--save_every_n_epochs', type=int, default=1)
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--device', type=str, default='cuda', choices=['cuda', 'cpu'])
    return parser


def build_tune_overrides(args):
    """平台参数 -> torchtune config 覆盖项（key=value 字符串列表）。"""
    overrides = [
        'output_dir=%s' % args.output_dir,
        'epochs=%d' % args.epochs,
        'batch_size=%d' % args.batch_size,
        'gradient_accumulation_steps=%d' % args.gradient_accumulation_steps,
        'optimizer.lr=%s' % args.learning_rate,
        'seed=%d' % args.seed,
        'device=%s' % args.device,
    ]
    if args.checkpoint_dir:
        overrides.append('checkpointer.checkpoint_dir=%s' % args.checkpoint_dir)
    if args.tokenizer_path:
        overrides.append('tokenizer.path=%s' % args.tokenizer_path)
    if args.dataset_source:
        overrides.append('dataset.source=%s' % args.dataset_source)
        overrides.append('dataset.split=%s' % args.dataset_split)
        overrides.append('dataset.conversation_column=%s' % args.dataset_conversation_column)
    if args.max_steps > 0:
        overrides.append('max_steps=%d' % args.max_steps)
    if args.save_every_n_epochs > 0:
        overrides.append('save_every_n_epochs=%d' % args.save_every_n_epochs)
    if args.recipe.startswith('lora_'):
        overrides.extend([
            'model.lora_rank=%d' % args.lora_rank,
            'model.lora_alpha=%d' % args.lora_alpha,
        ])
    return overrides


def build_command(args):
    config_name = args.config_name or DEFAULT_CONFIGS[args.recipe]
    if not args.checkpoint_dir or not args.tokenizer_path:
        raise ValueError('--checkpoint_dir 与 --tokenizer_path 不能为空')
    return ['tune', 'run', args.recipe, '--config', config_name] + build_tune_overrides(args)


def main(argv=None):
    args = build_parser().parse_args(argv)
    command = build_command(args)
    print('run torchtune: %s' % ' '.join(command), flush=True)
    subprocess.run(command, check=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
