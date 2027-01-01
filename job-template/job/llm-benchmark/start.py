# -*- coding: utf-8 -*-
"""大模型推理性能压测入口（start.py）。

上游项目：huggingface/optimum-benchmark（Apache-2.0）。它直接加载本地 HuggingFace
模型，支持 bitsandbytes 4bit/8bit 量化、指定 dtype、批大小/生成 token 数/迭代轮数，
并输出时延（latency）、吞吐（throughput）与显存/内存（memory）指标。
本脚本只做表单参数 -> optimum-benchmark Hydra 配置映射与结果汇总（summary/CSV）。
"""
import argparse
import csv
import json
import os
import re
import subprocess
import sys

QUANTIZATIONS = ('none', '4bit', '8bit')
DTYPES = ('auto', 'float16', 'bfloat16', 'float32')
DEFAULT_PROMPTS = [
    '介绍一下人工智能的发展历史。',
    '请写一个快速排序的 Python 函数。',
    'Explain the difference between TCP and UDP.',
    'What are the benefits of renewable energy?',
]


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
    parser = argparse.ArgumentParser(description='大模型推理性能压测（optimum-benchmark）')
    parser.add_argument('--model_path', type=str, default='',
                        help='本地 HF 模型路径或名，多个用逗号分隔')
    parser.add_argument('--output_dir', type=str, default='/mnt/output', help='结果输出目录')
    parser.add_argument('--prompts_path', type=str, default='',
                        help='测试集文件（txt/json/jsonl）；不填走内置 4 条默认 prompt')
    parser.add_argument('--quantization', type=str, default='none',
                        help='none/4bit/8bit，可逗号多选')
    parser.add_argument('--dtype', type=str, default='float16', choices=DTYPES, help='模型加载精度')
    parser.add_argument('--batch_size', type=int, default=1, help='每轮请求数')
    parser.add_argument('--iterations', type=int, default=20, help='正式评测轮数')
    parser.add_argument('--max_new_tokens', type=int, default=128, help='每条最大生成 token')
    parser.add_argument('--input_length', type=int, default=512, help='输入 prompt 最大 token')
    parser.add_argument('--device', type=str, default='cuda', choices=['cuda', 'cpu'])
    parser.add_argument('--trust_remote_code', type=str2bool, default=True)
    return parser


def split_csv(spec):
    items = [x.strip() for x in (spec or '').replace('，', ',').split(',') if x.strip()]
    if not items:
        raise ValueError('列表参数为空')
    return items


def parse_quantizations(spec):
    items = split_csv(spec)
    for item in items:
        if item not in QUANTIZATIONS:
            raise ValueError('不支持的量化方式 %s（可选 %s）' % (item, '/'.join(QUANTIZATIONS)))
    return items


def model_slug(model_path):
    base = model_path.rstrip('/').split('/')[-1] or 'model'
    return re.sub(r'[^A-Za-z0-9._-]', '_', base)


def load_prompts(prompts_path):
    """读取测试集 prompts（txt 按行 / jsonl 取 prompt 或 text 字段 / json 数组）。"""
    if not prompts_path:
        return list(DEFAULT_PROMPTS)
    if not os.path.isfile(prompts_path):
        raise FileNotFoundError('prompts_path 不存在: %s' % prompts_path)
    with open(prompts_path, encoding='utf-8') as handle:
        content = handle.read().strip()
    if not content:
        raise ValueError('prompts_path 文件为空: %s' % prompts_path)
    if prompts_path.endswith('.json'):
        data = json.loads(content)
        if not isinstance(data, list):
            raise ValueError('json prompts 文件应为数组')
        prompts = [d.get('prompt') or d.get('text') if isinstance(d, dict) else str(d) for d in data]
    elif prompts_path.endswith('.jsonl'):
        prompts = []
        for line in content.splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            value = row.get('prompt') or row.get('text') if isinstance(row, dict) else None
            if not value:
                raise ValueError('jsonl 行缺少 prompt/text 字段')
            prompts.append(value)
    else:
        prompts = [line for line in content.splitlines() if line.strip()]
    prompts = [p for p in prompts if isinstance(p, str) and p.strip()]
    if not prompts:
        raise ValueError('prompts_path 未解析出有效 prompt: %s' % prompts_path)
    return prompts


def build_benchmark_config(args, model_path, quantization, prompt_count):
    """生成 optimum-benchmark（Hydra）配置字典。"""
    backend = {
        'model': model_path,
        'device': args.device,
        'torch_dtype': args.dtype,
        'model_kwargs': {'trust_remote_code': args.trust_remote_code},
    }
    if quantization == '4bit':
        backend['quantization_config'] = {
            'quant_method': 'bitsandbytes',
            'load_in_4bit': True,
            'bnb_4bit_quant_type': 'nf4',
            'bnb_4bit_compute_dtype': 'float16',
            'bnb_4bit_use_double_quant': True,
        }
    elif quantization == '8bit':
        backend['quantization_config'] = {
            'quant_method': 'bitsandbytes',
            'load_in_4bit': False,
            'load_in_8bit': True,
            'llm_int8_threshold': 0.0,
        }
    scenario = {
        'iterations': args.iterations,
        'duration': 0,
        'warmup_runs': max(1, min(3, args.iterations)),
        'input_shapes': {
            'batch_size': args.batch_size,
            'sequence_length': args.input_length,
        },
        'generate_kwargs': {
            'max_new_tokens': args.max_new_tokens,
            'min_new_tokens': args.max_new_tokens,
        },
        'memory': True,
        'latency': True,
    }
    return {
        'defaults': ['benchmark', 'backend: pytorch', 'scenario: inference', 'launcher: process', '_self_'],
        'name': 'cube_bench_%s_%s' % (model_slug(model_path), quantization),
        'backend': backend,
        'scenario': scenario,
        'launcher': {},
        'print_report': False,
        'log_report': True,
        'prompt_count': prompt_count,
    }


def _target(report, name):
    value = report.get(name)
    return value if isinstance(value, dict) else {}


def normalize_report(report, model_path, quantization, batch_size):
    """把 optimum-benchmark benchmark_report.json 规整为统一指标字典。"""
    generate = _target(report, 'generate')
    decode = _target(report, 'decode')
    prefill = _target(report, 'prefill')
    latency = generate.get('latency') or {}
    throughput = decode.get('throughput') or generate.get('throughput') or {}
    memory = generate.get('memory') or _target(report, 'load_model').get('memory') or {}
    mean_latency = latency.get('mean')
    tokens_per_second = throughput.get('value')
    requests_per_second = None
    if isinstance(mean_latency, (int, float)) and mean_latency > 0:
        requests_per_second = batch_size / mean_latency
    return {
        'model': model_path,
        'quantization': quantization,
        'tokens_per_second': tokens_per_second,
        'requests_per_second': requests_per_second,
        'latency_mean_s': mean_latency,
        'latency_p50_s': latency.get('p50'),
        'latency_p95_s': latency.get('p95'),
        'latency_p99_s': latency.get('p99'),
        'prefill_latency_mean_s': (prefill.get('latency') or {}).get('mean'),
        'max_ram_mb': memory.get('max_ram'),
        'max_global_vram_mb': memory.get('max_global_vram'),
        'max_process_vram_mb': memory.get('max_process_vram'),
        'max_reserved_mb': memory.get('max_reserved'),
        'max_allocated_mb': memory.get('max_allocated'),
        'throughput_unit': throughput.get('unit'),
    }


DETAIL_FIELDS = [
    'model', 'quantization', 'tokens_per_second', 'requests_per_second', 'latency_mean_s',
    'latency_p50_s', 'latency_p95_s', 'latency_p99_s', 'prefill_latency_mean_s',
    'max_ram_mb', 'max_global_vram_mb', 'max_process_vram_mb', 'max_reserved_mb',
    'max_allocated_mb',
]
COMPARE_FIELDS = {
    'throughput_tokens.csv': 'tokens_per_second',
    'throughput_requests.csv': 'requests_per_second',
    'latency.csv': 'latency_mean_s',
    'memory.csv': 'max_global_vram_mb',
}


def write_reports(output_dir, rows):
    """写顶层 summary/summary_zh（嵌套 {model: {quant: 指标}}）与对比/明细 CSV。"""
    os.makedirs(output_dir, exist_ok=True)
    summary = {}
    for row in rows:
        summary.setdefault(row['model'], {})[row['quantization']] = {
            key: row.get(key) for key in DETAIL_FIELDS if key not in ('model', 'quantization')
        }
    for name in ('summary.json', 'summary_zh.json'):
        with open(os.path.join(output_dir, name), 'w', encoding='utf-8') as handle:
            json.dump(summary, handle, ensure_ascii=False, indent=2)
    columns = ['%s/%s' % (row['model'], row['quantization']) for row in rows]
    for filename, field in COMPARE_FIELDS.items():
        with open(os.path.join(output_dir, filename), 'w', encoding='utf-8', newline='') as handle:
            writer = csv.writer(handle)
            writer.writerow(['metric'] + columns)
            writer.writerow([field] + [row.get(field) for row in rows])
    with open(os.path.join(output_dir, 'summary_metrics_detail.csv'), 'w', encoding='utf-8', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(DETAIL_FIELDS)
        for row in rows:
            writer.writerow([row.get(field) for field in DETAIL_FIELDS])
    return summary


def run_single(args, model_path, quantization, prompt_count):
    """运行单个 (模型, 量化) 组合的 optimum-benchmark 并返回指标行。"""
    combo_dir = os.path.join(args.output_dir, model_slug(model_path), quantization)
    config_name = 'cube_bench_%s_%s' % (model_slug(model_path), quantization)
    os.makedirs(combo_dir, exist_ok=True)
    config = build_benchmark_config(args, model_path, quantization, prompt_count)
    with open(os.path.join(combo_dir, config_name + '.yaml'), 'w', encoding='utf-8') as handle:
        # JSON 是合法 YAML，OmegaConf/Hydra 可直接加载
        json.dump(config, handle, ensure_ascii=False, indent=2)
    env = dict(os.environ)
    env['OVERRIDE_BENCHMARKS'] = '1'
    cmd = ['optimum-benchmark', '--config-dir', combo_dir, '--config-name', config_name]
    print('run optimum-benchmark: %s (cwd=%s)' % (' '.join(cmd), combo_dir), flush=True)
    subprocess.run(cmd, cwd=combo_dir, check=True, env=env)
    report_path = os.path.join(combo_dir, 'benchmark_report.json')
    if not os.path.isfile(report_path):
        raise FileNotFoundError('optimum-benchmark 未产出报告: %s' % report_path)
    with open(report_path, encoding='utf-8') as handle:
        report = json.load(handle)
    row = normalize_report(report, model_path, quantization, args.batch_size)
    for name in ('summary.json', 'detail.csv', 'resource_samples.jsonl'):
        target = os.path.join(combo_dir, name)
        if name == 'summary.json':
            with open(target, 'w', encoding='utf-8') as handle:
                json.dump(row, handle, ensure_ascii=False, indent=2)
        elif name == 'detail.csv':
            with open(target, 'w', encoding='utf-8', newline='') as handle:
                writer = csv.writer(handle)
                writer.writerow(DETAIL_FIELDS)
                writer.writerow([row.get(field) for field in DETAIL_FIELDS])
        else:
            with open(target, 'w', encoding='utf-8') as handle:
                handle.write(json.dumps({
                    'max_ram_mb': row['max_ram_mb'],
                    'max_global_vram_mb': row['max_global_vram_mb'],
                    'max_process_vram_mb': row['max_process_vram_mb'],
                }, ensure_ascii=False) + '\n')
    return row


def main(argv=None):
    args = build_parser().parse_args(argv)
    models = split_csv(args.model_path)
    quantizations = parse_quantizations(args.quantization)
    prompts = load_prompts(args.prompts_path)
    if args.batch_size <= 0 or args.iterations <= 0:
        raise ValueError('--batch_size 与 --iterations 必须为正整数')
    rows = []
    for model_path in models:
        for quantization in quantizations:
            rows.append(run_single(args, model_path, quantization, len(prompts)))
    summary = write_reports(args.output_dir, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
