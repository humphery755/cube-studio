# -*- coding: utf-8 -*-
"""LLaMA-Factory 模型评估入口（start-eval.py）。

平台任务模板：llama-factory-eval。参数契约见官方文档 start-eval.py:26-34。
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cube_common import build_eval_config, write_config, run_llamafactory  # noqa: E402

__all__ = ['build_parser', 'main']


def build_parser():
    parser = argparse.ArgumentParser(description='LLaMA-Factory 模型评估')
    parser.add_argument('--model_path', type=str, default='', help='模型路径或 HF 名')
    parser.add_argument('--adapter_model_path', type=str, default='', help='LoRA 适配器路径')
    parser.add_argument('--finetuning_type', type=str, default='lora', choices=['full', 'freeze', 'lora'])
    parser.add_argument('--task', type=str, default='cmmlu_test', help='评估任务')
    parser.add_argument('--template', type=str, default='fewshot', help='对话模板')
    parser.add_argument('--lang', type=str, default='zh', choices=['en', 'zh'])
    parser.add_argument('--n_shot', type=int, default=5, help='few-shot 示例数')
    parser.add_argument('--output_dir', type=str, default='/mnt/output', help='结果输出目录')
    parser.add_argument('--batch_size', type=int, default=4)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if not args.model_path:
        raise ValueError('--model_path 不能为空')
    config_path = os.path.join(args.output_dir, 'cube_eval_config.json')
    write_config(build_eval_config(args), config_path)
    print('LLaMA-Factory eval config: %s' % build_eval_config(args), flush=True)
    return run_llamafactory('eval', config_path)


if __name__ == '__main__':
    sys.exit(main())
