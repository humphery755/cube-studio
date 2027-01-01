# -*- coding: utf-8 -*-
"""OpenCompass 大模型评测入口（start.py）。

上游项目：open-compass/opencompass（Apache-2.0）。通过 `opencompass` CLI 的
`--hf-path/--hf-type/--datasets/-w` 快捷参数调用上游 runner，不实现评测算法。
"""
import argparse
import os
import re
import subprocess

DATASETS_CHOICES = [
    'gsm8k', 'math', 'cmmlu', 'ceval', 'mmlu', 'humaneval', 'mbpp', 'triviaqa', 'drop', 'nq',
    'demo_showcase_em', 'demo_showcase_f1', 'demo_showcase_match', 'demo_showcase_bleu',
    'demo_showcase_rouge', 'demo_showcase_code', 'demo_showcase_math',
]


def build_parser():
    parser = argparse.ArgumentParser(description='OpenCompass 模型评测')
    parser.add_argument('--model_path', type=str, default='',
                        help='模型名或本地路径，多个用英文逗号分隔')
    parser.add_argument('--datasets', type=str, default='gsm8k',
                        help='数据集名，多个用英文逗号分隔')
    parser.add_argument('--hf_type', type=str, default='chat', choices=['chat', 'base'],
                        help='chat=对话/指令微调模型，base=基础因果 LM')
    parser.add_argument('--output_path', type=str,
                        default='/mnt/{{creator}}/pipeline/example/export-result',
                        help='评估结果与汇总输出目录')
    return parser


def split_csv(spec):
    """逗号分隔列表（兼容中文逗号），去空项并报错空列表。"""
    items = [item.strip() for item in (spec or '').replace('，', ',').split(',') if item.strip()]
    if not items:
        raise ValueError('参数为空或只包含分隔符')
    return items


def model_slug(model_path):
    """把模型路径转为安全的输出子目录名。"""
    base = model_path.rstrip('/').split('/')[-1] or 'model'
    return re.sub(r'[^A-Za-z0-9._-]', '_', base)


def build_commands(args):
    """为每个模型生成一条 opencompass 评测命令。"""
    models = split_csv(args.model_path)
    datasets = split_csv(args.datasets)
    commands = []
    for model in models:
        work_dir = args.output_path
        if len(models) > 1:
            work_dir = os.path.join(args.output_path, model_slug(model))
        cmd = [
            'opencompass',
            '--hf-path', model,
            '--hf-type', args.hf_type,
            '--datasets', *datasets,
            '-w', work_dir,
        ]
        commands.append(cmd)
    return commands


def main(argv=None):
    args = build_parser().parse_args(argv)
    for cmd in build_commands(args):
        print('run opencompass: %s' % ' '.join(cmd), flush=True)
        subprocess.run(cmd, check=True)
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(main())
