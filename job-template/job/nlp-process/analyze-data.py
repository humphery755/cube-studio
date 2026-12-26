# -*- coding: utf-8 -*-
"""nlp-analyze-data：大模型自动分类（领域/任务/语言）+ 质量指标。

读取每行一句话的文本（.txt/.csv/.jsonl/.jsonl.gz，文件/目录/逗号列表/glob），
分批交大模型归入 --domains/--tasks/--languages 类别（不填则模型自动分类），
计算质量指标，输出领域/任务/语言分布统计、质量指标明细/汇总 CSV 及图表。

LLM 走 OpenAI 兼容接口，经 --api-url/--api-key/--model 或环境变量
API_URL/API_KEY/MODEL 配置；缺 API 地址显式报错非零退出。
"""
import argparse
import glob
import gzip
import json
import os
import sys

from common import chat_completion, extract_json, resolve_llm_config, write_text


def iter_lines(input_spec):
    """展开每行一句话；.jsonl/.jsonl.gz 取 instruction/text 字段，否则整行作为文本。"""
    paths = []
    for item in input_spec.split(','):
        item = item.strip()
        if not item:
            continue
        if os.path.isdir(item):
            for root, _dirs, files in os.walk(item):
                for name in sorted(files):
                    paths.append(os.path.join(root, name))
        elif glob.has_magic(item):
            paths.extend(sorted(g for g in glob.glob(item) if os.path.isfile(g)))
        elif os.path.isfile(item):
            paths.append(item)
        else:
            raise ValueError('输入不存在: %s' % item)
    if not paths:
        raise ValueError('输入 %s 未展开出任何文件' % input_spec)
    lines = []
    for path in paths:
        open_fn = gzip.open if path.endswith('.gz') else open
        mode = 'rt' if path.endswith('.gz') else 'r'
        with open_fn(path, mode, encoding='utf-8') as f:
            if path.endswith(('.jsonl', '.jsonl.gz')):
                for raw in f:
                    raw = raw.strip()
                    if not raw:
                        continue
                    record = json.loads(raw)
                    text = record.get('instruction') or record.get('text') or raw
                    lines.append(str(text))
            else:
                lines.extend(line.rstrip('\n') for line in f if line.strip())
    return lines


def classify_batch(config, texts, domains, tasks, languages):
    """单批文本 → 模型返回 per-item {domain, task, language} 列表。

    domains/tasks/languages 传入时约束模型从中选择；否则自动分类。
    """
    constraints = []
    if domains:
        constraints.append('domain ∈ {' + ','.join(x for x in domains) + '}')
    if tasks:
        constraints.append('task ∈ {' + ','.join(x for x in tasks) + '}')
    if languages:
        constraints.append('language ∈ {' + ','.join(x for x in languages) + '}')
    schema = '[{"text_index": 0, "domain": "…", "task": "…", "language": "…"}, ...]'
    prompt = (
        '将下列短文本逐条分类。' + ('只能从给定类别中取值：' + '；'.join(constraints) if constraints else '自由分类') +
        '。语言用 zh/en/ja/ko/other。仅输出 JSON 数组：%s\n文本:\n' % schema +
        '\n'.join('[%d] %s' % (i, t[:2000]) for i, t in enumerate(texts))
    )
    reply = chat_completion(config, [{'role': 'system', 'content': '你是文本分类器，只输出 JSON。'},
                                     {'role': 'user', 'content': prompt}])
    parsed = extract_json(reply)
    if isinstance(parsed, dict) and isinstance(parsed.get('results'), list):
        parsed = parsed['results']
    if not isinstance(parsed, list):
        raise RuntimeError('大模型分类返回非 JSON 数组: %r' % reply[:300])
    result = []
    for i, item in enumerate(parsed):
        if isinstance(item, dict):
            result.append({
                'domain': str(item.get('domain', 'unknown')),
                'task': str(item.get('task', 'unknown')),
                'language': str(item.get('language', 'unknown')),
            })
        else:
            raise RuntimeError('大模型分类条目非法: %r' % (item,))
    if len(result) != len(texts):
        # 模型偶发漏标/多标：超出部分取 first N——差值显式提示，不静默
        if len(result) > len(texts):
            print('提示: 模型返回 %d 条超过本批 %d 条，已截断' % (len(result), len(texts)), file=sys.stderr)
            result = result[:len(texts)]
        else:
            print('提示: 模型返回 %d 条少于本批 %d 条，缺项补 unknown'
                  % (len(result), len(texts)), file=sys.stderr)
            result = result + [{'domain': 'unknown', 'task': 'unknown', 'language': 'unknown'}] * (
                len(texts) - len(result))
    return result


def quality_metrics(text):
    cjk = sum(1 for c in text if '一' <= c <= '鿿')
    return {
        'char_num': len(text),
        'chinese_ratio': round(cjk / len(text), 4) if text else 0.0,
        'digit_num': sum(1 for c in text if c.isdigit()),
        'punct_num': sum(1 for c in text if not c.isalnum() and not c.isspace()),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description='nlp-analyze-data 大模型自动分类')
    parser.add_argument('--input', required=True, help='输入数据（每行一句话；文件/目录/逗号列表/glob）')
    parser.add_argument('--output', default='/mnt/{creator}/pipeline/text-dataset', help='输出目录')
    parser.add_argument('--plots', default='true', help='是否输出图表 true/false')
    parser.add_argument('--batch-size', type=int, default=10, help='大模型批处理大小')
    parser.add_argument('--domains', default='', help='领域类别，逗号分隔（不填则模型自动分类）')
    parser.add_argument('--tasks', default='', help='任务类别，逗号分隔')
    parser.add_argument('--languages', default='', help='语言类别，逗号分隔')
    parser.add_argument('--llm-params', default='', help='大模型超参数 JSON')
    parser.add_argument('--api-url', default='', help='OpenAI 兼容 API 地址（回落环境变量 API_URL）')
    parser.add_argument('--api-key', default='', help='API 密钥（回落环境变量 API_KEY）')
    parser.add_argument('--model', default='', help='模型名（回落环境变量 MODEL）')
    args = parser.parse_args(argv)

    config = resolve_llm_config(args.api_url, args.api_key, args.model, args.llm_params)
    domains = [x for x in args.domains.split(',') if x]
    tasks = [x for x in args.tasks.split(',') if x]
    languages = [x for x in args.languages.split(',') if x]
    texts = iter_lines(args.input)
    if not texts:
        raise ValueError('输入无任何文本行')

    rows = []
    for start in range(0, len(texts), max(1, args.batch_size)):
        chunk = texts[start:start + args.batch_size]
        classified = classify_batch(config, chunk, domains, tasks, languages)
        for idx, text in enumerate(chunk):
            row = {'index': start + idx, 'text': text[:200]}
            row.update(classified[idx])
            row.update(quality_metrics(text))
            rows.append(row)

    os.makedirs(args.output, exist_ok=True)
    detail_path = os.path.join(args.output, 'quality_metrics.csv')
    with open(detail_path, 'w', encoding='utf-8', newline='') as f:
        import csv
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    summary = []
    for field in ('domain', 'task', 'language'):
        counts = {}
        for row in rows:
            counts[row[field]] = counts.get(row[field], 0) + 1
        summary.append({'field': field, 'distribution': json.dumps(counts, ensure_ascii=False)})
    summary_path = os.path.join(args.output, 'summary.csv')
    with open(summary_path, 'w', encoding='utf-8', newline='') as f:
        import csv
        writer = csv.DictWriter(f, fieldnames=['field', 'distribution'])
        writer.writeheader()
        writer.writerows(summary)

    plot_dir = None
    if args.plots.lower() == 'true':
        plot_dir = _plot_distributions(rows, args.output)
    print('分析完成: %d 条 → %s%s' % (len(rows), args.output,
          ('；图表 → %s' % plot_dir) if plot_dir else ''))
    return 0


def _plot_distributions(rows, output_dir):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    plot_dir = os.path.join(output_dir, 'plots')
    os.makedirs(plot_dir, exist_ok=True)
    if not rows:
        return plot_dir
    for field in ('domain', 'task', 'language'):
        counts = {}
        for row in rows:
            counts[row[field]] = counts.get(row[field], 0) + 1
        labels = list(counts.keys())
        values = list(counts.values())
        fig, ax = plt.subplots(figsize=(8, 4))
        ax.bar(labels, values)
        ax.set_title('%s distribution' % field)
        ax.tick_params(axis='x', rotation=45, labelsize=8)
        fig.tight_layout()
        fig.savefig(os.path.join(plot_dir, '%s.png' % field))
        plt.close(fig)
    return plot_dir


if __name__ == '__main__':
    from common import run_cli
    run_cli(main)