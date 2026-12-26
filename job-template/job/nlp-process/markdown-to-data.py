# -*- coding: utf-8 -*-
"""markdown-to-qa（markdown-to-data.py）：Markdown/TXT → Alpaca/ShareGPT QA 数据集。

分块 → 大模型抽取文档上下文（摘要/关键点/实体；抽取失败回退规则摘要）→ 按 chunk×模板
生成候选问答对并去重 → 按质量评分重试（≤ max_quality_retry 次）/剔除低分样本。
LLM 走 OpenAI 兼容接口（--api-url/--api-key/--model 或环境变量）；缺 API 地址显式报错。
"""
import argparse
import json
import os

from common import bool_arg, iter_input_files, resolve_llm_config, run_cli, write_text
from qa_llm import assemble, chunk_text, extract_context, generate_qa, quality_score


def main(argv=None):
    parser = argparse.ArgumentParser(description='markdown-to-qa 文本转问答对')
    parser.add_argument('--input', required=True, help='输入 .md/.txt（文件/目录/逗号列表/glob）')
    parser.add_argument('--output', required=True, help='输出数据集 JSON 路径')
    parser.add_argument('--format', default='alpaca', choices=['alpaca', 'sharegpt'])
    parser.add_argument('--expand_qa', default='false', help='是否继续举一反三扩展 true/false')
    parser.add_argument('--expand_num', type=int, default=3, help='每条扩展问题数')
    parser.add_argument('--api-url', default='', help='OpenAI 兼容 API 地址（回落环境变量 API_URL）')
    parser.add_argument('--api-key', default='', help='API 密钥（回落环境变量 API_KEY）')
    parser.add_argument('--model', default='', help='模型名（回落环境变量 MODEL）')
    parser.add_argument('--llm-params', default='', help='大模型超参数 JSON')
    parser.add_argument('--chunk_size', type=int, default=2000, help='分块字符数')
    parser.add_argument('--chunk_overlap', type=int, default=200, help='分块重叠字符数')
    parser.add_argument('--min_chunk_chars', type=int, default=80, help='少于该字符数的块跳过')
    parser.add_argument('--qa_per_chunk', type=int, default=3, help='每块生成问题数')
    parser.add_argument('--min_quality_score', type=float, default=0.7, help='最低保留质量分')
    parser.add_argument('--max_quality_retry', type=int, default=2, help='质量优化最大重试次数')
    parser.add_argument('--metadata_output', default='', help='（为空写 ${output}.metadata.json）')
    args = parser.parse_args(argv)

    config = resolve_llm_config(args.api_url, args.api_key, args.model, args.llm_params)
    expand_qa = bool_arg(args.expand_qa, '--expand_qa')
    paths = iter_input_files(args.input, exts=('.md', '.txt'))

    all_qa, seen = [], set()
    for path in paths:
        with open(path, encoding='utf-8') as f:
            text = f.read()
        for chunk in chunk_text(text, args.chunk_size, args.chunk_overlap):
            if len(chunk.strip()) < args.min_chunk_chars:
                continue
            context = extract_context(config, chunk)
            questions, answers = generate_qa(config, chunk, context, args.qa_per_chunk)
            for q, a in zip(questions, answers):
                key = q.strip().lower()
                if key in seen or not q.strip() or not a.strip():
                    continue
                score, retries = quality_score(config, (q, a)), 0
                while score < args.min_quality_score and retries < args.max_quality_retry:
                    retries += 1
                    questions, answers = generate_qa(config, chunk, context, args.qa_per_chunk)
                    if not questions:
                        break
                    q, a = questions[0], answers[0]
                    key = q.strip().lower()
                    if key in seen:
                        break
                    score = quality_score(config, (q, a))
                if score >= args.min_quality_score:
                    seen.add(key)
                    all_qa.append((q, a))
    if expand_qa and all_qa:
        from qa_llm import expand_qa_pairs
        expanded = expand_qa_pairs(config, all_qa, args.expand_num)
        all_qa.extend(expanded)

    records = assemble(all_qa, args.format)
    write_text(args.output, json.dumps(records, ensure_ascii=False, indent=2))
    metadata = {
        'source_files': [os.path.basename(p) for p in paths],
        'qa_count': len(all_qa),
        'format': args.format,
        'expand_qa': expand_qa,
        'config': {'chunk_size': args.chunk_size, 'chunk_overlap': args.chunk_overlap,
                   'min_chunk_chars': args.min_chunk_chars, 'qa_per_chunk': args.qa_per_chunk,
                   'min_quality_score': args.min_quality_score,
                   'max_quality_retry': args.max_quality_retry},
    }
    meta_path = args.metadata_output or (args.output + '.metadata.json')
    write_text(meta_path, json.dumps(metadata, ensure_ascii=False, indent=2))
    print('转换完成: %d 输入, %d QA 对 → %s' % (len(paths), len(all_qa), args.output))
    return 0


if __name__ == '__main__':
    run_cli(main)