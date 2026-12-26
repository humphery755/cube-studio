# -*- coding: utf-8 -*-
"""question-generation：文本 → 大模型生成问题列表（只出问题，不出答案）。

与 markdown-to-qa 同栈（qa_llm），独立运行文件。输出 JSON 数组 [{"question": ...}]；
LLM 走 OpenAI 兼容接口，缺 API 地址显式报错非零退出。
"""
import argparse
import json
import os

from common import chat_completion, extract_json, iter_input_files, resolve_llm_config, run_cli, write_text


def generate_questions(config, text, count):
    """单文档问题生成：LLM 返回问题列表（非空校验）。"""
    prompt = ('阅读以下文本，生成 %d 个适合考核/检索的问题（不出答案）。'
              '只输出 JSON 数组：["问题1", "问题2", ...]\n文本:\n%s' % (int(count), text[:4000]))
    reply = chat_completion(config, [{'role': 'user', 'content': prompt}])
    parsed = extract_json(reply)
    if isinstance(parsed, dict):
        for key in ('questions', 'data', 'result'):
            if isinstance(parsed.get(key), list):
                parsed = parsed[key]
                break
    if not isinstance(parsed, list):
        raise ValueError('问题生成返回非 JSON 数组: %r' % reply[:200])
    questions = [str(x).strip() for x in parsed if str(x).strip()]
    if not questions:
        raise ValueError('问题生成为空')
    return questions


def main(argv=None):
    parser = argparse.ArgumentParser(description='question-generation 文本问题生成')
    parser.add_argument('--input', required=True, help='输入文本文件/目录/逗号列表/glob')
    parser.add_argument('--output', required=True, help='输出 JSON（[{"question": ...}]）')
    parser.add_argument('--questions_per_file', type=int, default=5, help='每文档生成问题数')
    parser.add_argument('--api-url', default='')
    parser.add_argument('--api-key', default='')
    parser.add_argument('--model', default='')
    parser.add_argument('--llm-params', default='')
    args = parser.parse_args(argv)

    config = resolve_llm_config(args.api_url, args.api_key, args.model, args.llm_params)
    paths = iter_input_files(args.input, exts=('.md', '.txt'))
    items = []
    for path in paths:
        with open(path, encoding='utf-8') as f:
            text = f.read()
        for question in generate_questions(config, text, args.questions_per_file):
            items.append({'question': question, 'source': os.path.basename(path)})
    write_text(args.output, json.dumps(items, ensure_ascii=False, indent=2))
    print('问题生成完成: %d 输入, %d 问题 → %s' % (len(paths), len(items), args.output))
    return 0


if __name__ == '__main__':
    run_cli(main)