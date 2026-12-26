# -*- coding: utf-8 -*-
"""question-answer-extension：输入问答对数据集 → 大模型举一反三扩展（独立运行文件）。

与 expand-dataset llm 模式同栈（qa_llm.expand_qa_pairs）；输入自动识别 Alpaca/ShareGPT。
LLM 缺 API 地址显式报错非零退出。
"""
import argparse
import json

from common import bool_arg, resolve_llm_config, run_cli, write_text
from qa_llm import assemble, expand_qa_pairs, load_records


def main(argv=None):
    parser = argparse.ArgumentParser(description='question-answer-extension 问答对扩展')
    parser.add_argument('--input', required=True, help='输入 QA JSON（Alpaca/ShareGPT 自动识别）')
    parser.add_argument('--output', required=True, help='输出数据集 JSON')
    parser.add_argument('--format', default='alpaca', choices=['alpaca', 'sharegpt'])
    parser.add_argument('--expand_num', type=int, default=3, help='每条扩展问题数')
    parser.add_argument('--keep_original', default='true', help='是否保留原始数据 true/false')
    parser.add_argument('--api-url', default='')
    parser.add_argument('--api-key', default='')
    parser.add_argument('--model', default='')
    parser.add_argument('--llm-params', default='')
    args = parser.parse_args(argv)

    config = resolve_llm_config(args.api_url, args.api_key, args.model, args.llm_params)
    keep_original = bool_arg(args.keep_original, '--keep_original')
    records = load_records(args.input)
    outputs = list(records) if keep_original else []
    outputs.extend(expand_qa_pairs(config, records, args.expand_num))
    write_text(args.output, json.dumps(assemble(outputs, args.format), ensure_ascii=False, indent=2))
    print('问答对扩展完成: 原始 %d 条, 输出 %d 条 → %s'
          % (len(records), len(outputs), args.output))
    return 0


if __name__ == '__main__':
    run_cli(main)