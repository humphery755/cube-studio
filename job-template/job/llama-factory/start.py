# -*- coding: utf-8 -*-
"""LLaMA-Factory SFT 微调入口（start.py）。

平台任务模板：deepseek / llama-factory-sft。
参数契约对齐官方文档 05-任务模板/05-大模型.md llama-factory 节（start.py:47-67）。
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cube_common import (  # noqa: E402
    DEFAULT_MODEL_NAME, DEFAULT_TEMPLATE, DEFAULT_DATASET,
    str2bool, build_train_config, run_train_stage,
)

__all__ = ['build_parser', 'main']


def build_parser():
    parser = argparse.ArgumentParser(description='LLaMA-Factory SFT 训练')
    parser.add_argument('--stage', type=str, default='sft', help='训练阶段')
    parser.add_argument('--do_train', type=str2bool, default=True, help='是否训练')
    parser.add_argument('--model_name', type=str, default=DEFAULT_MODEL_NAME, help='模型名（未传 model_path 时使用）')
    parser.add_argument('--model_path', type=str, default='', help='本地模型路径（配置后忽略 model_name）')
    parser.add_argument('--dataset', type=str, default=DEFAULT_DATASET, help='数据集名（逗号分隔）')
    parser.add_argument('--template', type=str, default=DEFAULT_TEMPLATE, help='对话模板')
    parser.add_argument('--finetuning_type', type=str, default='lora', choices=['full', 'freeze', 'lora'])
    parser.add_argument('--lora_target', type=str, default='all', help='LoRA 目标模块')
    parser.add_argument('--output_dir', type=str, default='/mnt/output', help='输出目录')
    parser.add_argument('--per_device_train_batch_size', type=int, default=4)
    parser.add_argument('--gradient_accumulation_steps', type=int, default=4)
    parser.add_argument('--lr_scheduler_type', type=str, default='cosine')
    parser.add_argument('--logging_steps', type=int, default=10)
    parser.add_argument('--save_steps', type=int, default=100)
    parser.add_argument('--learning_rate', type=float, default=5e-5)
    parser.add_argument('--num_train_epochs', type=float, default=3)
    parser.add_argument('--max_samples', type=int, default=300, help='最大样本数（<=0 不限制）')
    parser.add_argument('--max_grad_norm', type=float, default=1.0)
    parser.add_argument('--quantization_bit', type=str, default='none', choices=['4', '8', 'none'])
    parser.add_argument('--fp16', type=str2bool, default=True)
    parser.add_argument('--merge_lora', type=str2bool, default=False, help='训练后合并 LoRA 导出')
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.finetuning_type != 'lora' and args.merge_lora:
        raise ValueError('--merge_lora 仅支持 finetuning_type=lora')
    print('LLaMA-Factory SFT config: %s' % build_train_config(args), flush=True)
    return run_train_stage(args)


if __name__ == '__main__':
    sys.exit(main())
