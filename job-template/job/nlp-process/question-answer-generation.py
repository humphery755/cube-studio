# -*- coding: utf-8 -*-
"""question-answer-generation：文本 → 大模型生成问答对数据集（Alpaca/ShareGPT）。

与 markdown-to-qa 同栈（qa_llm），独立运行文件——按整文档生成，无 markdown 分块/质量门禁。
LLM 缺 API 地址显式报错非零退出。
"""
import argparse
import json

from common import bool_arg, iter_input_files, resolve_llm_config, run_cli, write_text
from qa_llm import assemble, generate_qa, rule_summary


def main(argv=None):
    parser = argparse.ArgumentParser(description='question-answer-generation 文本问答对生成')
    parser.add_argument('--input', required=True, help='输入文本文件/目录/逗号列表/glob')
    parser.add_argument('--output', required=True, help='输出数据集 JSON')
    parser.add_argument('--format', default='alpaca', choices=['alpaca', 'sharegpt'])
    parser.add_argument('--qa_per_file', type=int, default=5, help='每文档生成问答对数')
    parser.add_argument('--api-url', default='')
    parser.add_argument('--api-key', default='')
    parser.add_argument('--model', default='')
    parser.add_argument('--llm-params', default='')
    args = parser.parse_args(argv)

    config = resolve_llm_config(args.api_url, args.api_key, args.model, args.llm_params)
    paths = iter_input_files(args.input, exts=('.md', '.txt'))
    records = []
    for path in paths:
        with open(path, encoding='utf-8') as f:
            text = f.read()
        context = rule_summary(text)
        questions, answers = generate_qa(config, text[:4000], context, args.qa_per_file)
        for q, a in zip(questions, answers):
            records.append((q, a))
    dataset = assemble(records, args.format)
    write_text(args.output, json.dumps(dataset, ensure_ascii=False, indent=2))
    print('问答对生成完成: %d 输入, %d QA 对 → %s' % (len(paths), len(records), args.output))
    return 0


if __name__ == '__main__':
    run_cli(main)