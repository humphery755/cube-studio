# -*- coding: utf-8 -*-
"""大模型自动评测与报告入口（start.py）。

上游项目：EleutherAI/lm-evaluation-harness（MIT，命令 `lm_eval`）。
本脚本只做参数适配、调用上游评测与结果摘要报告（summary.json / report.md）。
"""
import argparse
import json
import os
import subprocess
import sys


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
    parser = argparse.ArgumentParser(description='lm-evaluation-harness 大模型评测')
    parser.add_argument('--model_path', type=str, default='', help='本地 HF 模型路径或模型名')
    parser.add_argument('--model_endpoint', type=str, default='',
                        help='OpenAI 兼容推理服务地址（如 http://host:8000/v1），配置后走 local-chat-completions')
    parser.add_argument('--model_name', type=str, default='',
                        help='endpoint 模式下的模型名（为空则取 model_path 末段）')
    parser.add_argument('--api_key', type=str, default='', help='endpoint 模式 API Key')
    parser.add_argument('--eval_dataset', type=str, default='mmlu',
                        help='lm_eval 任务名，多个用逗号分隔')
    parser.add_argument('--metrics', type=str, default='',
                        help='报告保留的指标名前缀，逗号分隔（如 acc,pass@1）；为空输出全部指标')
    parser.add_argument('--output_dir', type=str, default='/mnt/output', help='结果与报告输出目录')
    parser.add_argument('--batch_size', type=str, default='auto', help='批大小（auto 或整数）')
    parser.add_argument('--num_fewshot', type=int, default=0)
    parser.add_argument('--limit', type=str, default='', help='每任务最大样本数（为空不限制）')
    parser.add_argument('--max_new_tokens', type=int, default=1024)
    parser.add_argument('--device', type=str, default='cuda:0')
    parser.add_argument('--dtype', type=str, default='auto',
                        choices=['auto', 'float16', 'bfloat16', 'float32'])
    parser.add_argument('--trust_remote_code', type=str2bool, default=True)
    parser.add_argument('--num_concurrent', type=int, default=1,
                        help='endpoint 模式并发请求数')
    parser.add_argument('--apply_chat_template', type=str2bool, default=False)
    return parser


def split_csv(spec):
    items = [x.strip() for x in (spec or '').replace('，', ',').split(',') if x.strip()]
    if not items:
        raise ValueError('列表参数为空')
    return items


def _bool_str(value):
    return 'True' if value else 'False'


def build_lm_eval_command(args):
    """构造 lm_eval 调用命令。"""
    if not args.model_path and not args.model_endpoint:
        raise ValueError('--model_path 与 --model_endpoint 至少配置一个')
    tasks = split_csv(args.eval_dataset)
    cmd = [sys.executable, '-m', 'lm_eval']
    if args.model_endpoint:
        name = args.model_name or os.path.basename(args.model_path.rstrip('/')) or 'model'
        tokenizer = args.model_path or name
        model_args = ','.join([
            'model=%s' % name,
            'base_url=%s' % args.model_endpoint,
            'tokenizer_backend=huggingface',
            'tokenizer=%s' % tokenizer,
            'num_concurrent=%d' % args.num_concurrent,
            'max_retries=3',
        ])
        cmd += ['--model', 'local-chat-completions', '--model_args', model_args]
        if args.api_key:
            os.environ.setdefault('OPENAI_API_KEY', args.api_key)
    else:
        model_args = ','.join([
            'pretrained=%s' % args.model_path,
            'trust_remote_code=%s' % _bool_str(args.trust_remote_code),
            'dtype=%s' % args.dtype,
        ])
        cmd += ['--model', 'hf', '--model_args', model_args,
                '--device', args.device]
    cmd += ['--tasks'] + tasks
    cmd += ['--batch_size', args.batch_size]
    if args.num_fewshot:
        cmd += ['--num_fewshot', str(args.num_fewshot)]
    if args.limit:
        cmd += ['--limit', args.limit]
    if args.apply_chat_template:
        cmd.append('--apply_chat_template')
    if args.max_new_tokens > 0:
        cmd += ['--gen_kwargs', 'max_new_tokens=%d' % args.max_new_tokens]
    cmd += ['--output_path', os.path.join(args.output_dir, 'raw'), '--log_samples']
    return cmd


def summarize_results(results, metrics_filter=''):
    """从 lm_eval 结果 JSON 提取 {task: {metric: value}}，按 metrics_filter 过滤。"""
    raw_results = results.get('results')
    if not isinstance(raw_results, dict):
        raise ValueError('lm_eval 结果缺少 results 字段')
    prefixes = set(split_csv(metrics_filter)) if metrics_filter.strip() else None
    summary = {}
    for task, metrics in raw_results.items():
        kept = {}
        for metric, value in metrics.items():
            if metric == 'alias' and not prefixes:
                continue
            if prefixes is None:
                kept[metric] = value
                continue
            metric_head = metric.split(',')[0]
            if metric in prefixes or metric_head in prefixes:
                kept[metric] = value
        summary[task] = kept
    return summary


def render_markdown(summary):
    """生成 Markdown 评测报告。"""
    lines = ['# 大模型评测报告', '', '| 任务 | 指标 | 值 |', '| --- | --- | --- |']
    for task in sorted(summary):
        metrics = summary[task]
        if not metrics:
            lines.append('| %s | - | - |' % task)
            continue
        for metric in sorted(metrics):
            lines.append('| %s | %s | %s |' % (task, metric, metrics[metric]))
    return '\n'.join(lines) + '\n'


def find_result_json(output_root):
    """在 lm_eval 输出目录下寻找最新的 results JSON 文件。"""
    candidates = []
    for root, _dirs, files in os.walk(output_root):
        for name in files:
            if not name.endswith('.json'):
                continue
            path = os.path.join(root, name)
            try:
                with open(path, encoding='utf-8') as f:
                    data = json.load(f)
            except (ValueError, OSError):
                continue
            if isinstance(data, dict) and 'results' in data:
                candidates.append((os.path.getmtime(path), path, data))
    if not candidates:
        raise FileNotFoundError('未在 %s 找到 lm_eval 结果 JSON' % output_root)
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][2]


def main(argv=None):
    args = build_parser().parse_args(argv)
    cmd = build_lm_eval_command(args)
    print('run lm_eval: %s' % ' '.join(cmd), flush=True)
    subprocess.run(cmd, check=True)
    results = find_result_json(os.path.join(args.output_dir, 'raw'))
    summary = summarize_results(results, args.metrics)
    os.makedirs(args.output_dir, exist_ok=True)
    with open(os.path.join(args.output_dir, 'summary.json'), 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    with open(os.path.join(args.output_dir, 'report.md'), 'w', encoding='utf-8') as f:
        f.write(render_markdown(summary))
    print(render_markdown(summary), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
