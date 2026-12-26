# -*- coding: utf-8 -*-
"""expand-qa（expand-dataset.py）：已有 QA 数据集「举一反三」与/或离线规则增强。

augment_mode = llm / rule / both：
- llm：大模型对每条 QA 生成 expand_num 条改写（qa_llm.expand_qa_pairs）；
- rule：同义词替换/近音字替换/随机插入/随机交换/随机删除（概率与种子可控）；
- both：llm + rule。

输入 QA JSON 自动识别 Alpaca/ShareGPT；--format 决定输出格式；
LLM 模式缺 API 地址显式报错非零退出。
"""
import argparse
import json
import random

import jieba

from common import bool_arg, resolve_llm_config, run_cli, write_text
from qa_llm import assemble, expand_qa_pairs, load_records

METHODS = ('synonym_replace', 'homophone_replace', 'random_insert',
           'random_swap', 'random_delete')


def load_dict(raw, name):
    """词典参数：JSON 对象 {词: [替换项,...]}。"""
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError('%s 不是合法 JSON 对象: %s' % (name, e))
    if not isinstance(parsed, dict):
        raise ValueError('%s 期望 JSON 对象，当前: %s' % (name, type(parsed).__name__))
    for key, values in parsed.items():
        if not isinstance(values, list) or not values:
            raise ValueError('%s 的键 %r 期望非空数组值' % (name, key))
    return parsed


def load_insert_words(raw):
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(x) for x in parsed]
    except json.JSONDecodeError:
        pass
    return [x for x in raw.split(',') if x]


def parse_fields(raw):
    fields = [x.strip() for x in raw.split(',') if x.strip()]
    bad = set(fields) - {'instruction', 'output'}
    if bad:
        raise ValueError('--augment_fields 仅支持 instruction/output，非法: %s' % sorted(bad))
    return fields


def _tokens(text):
    return [t for t in jieba.lcut(text) if t.strip()]


def rule_augment_text(text, methods, synonym, homophone, insert_words, probs, rng):
    """规则增强单条文本；返回 (新文本, 实际使用的方法集合)。

    同义/近音替换在原文层级按词典键短语匹配（jieba 分词会把「机器学习」拆开，
    token 级匹配使词典形同虚设）；插入/交换/删除在 token 级操作。
    """
    used = set()
    if 'synonym_replace' in methods:
        for key in synonym:
            if key in text and rng.random() < probs['replace']:
                text = text.replace(key, rng.choice(synonym[key]))
                used.add('synonym_replace')
    if 'homophone_replace' in methods:
        for key in homophone:
            if key in text and rng.random() < probs['replace']:
                text = text.replace(key, rng.choice(homophone[key]))
                used.add('homophone_replace')
    tokens = _tokens(text)
    if 'random_insert' in methods and insert_words and rng.random() < probs['insert']:
        tokens.insert(rng.randrange(len(tokens) + 1), rng.choice(insert_words))
        used.add('random_insert')
    if 'random_swap' in methods and len(tokens) >= 2 and rng.random() < probs['swap']:
        i = rng.randrange(len(tokens) - 1)
        tokens[i], tokens[i + 1] = tokens[i + 1], tokens[i]
        used.add('random_swap')
    if 'random_delete' in methods and len(tokens) > 1 and rng.random() < probs['delete']:
        del tokens[rng.randrange(len(tokens))]
        used.add('random_delete')
    return ''.join(tokens), used


def parse_probs(args):
    probs = {}
    for key in ('replace_prob', 'insert_prob', 'swap_prob', 'delete_prob'):
        value = float(getattr(args, key))
        if not (0.0 <= value <= 1.0):
            raise ValueError('--%s 期望 [0,1] 概率，当前: %r' % (key, value))
        probs[key[:-5]] = value  # replace / insert / swap / delete
    return probs


def parse_methods(raw):
    methods = [x.strip() for x in raw.split(',') if x.strip()]
    bad = set(methods) - set(METHODS)
    if bad:
        raise ValueError('--augment_methods 非法: %s（可用 %s）'
                         % (sorted(bad), ','.join(METHODS)))
    return methods


def main(argv=None):
    parser = argparse.ArgumentParser(description='expand-qa QA 数据集扩展与增强')
    parser.add_argument('--input', required=True, help='输入 QA JSON（Alpaca/ShareGPT 自动识别）')
    parser.add_argument('--output', required=True, help='输出 JSON')
    parser.add_argument('--format', default='alpaca', choices=['alpaca', 'sharegpt'], help='输出格式')
    parser.add_argument('--expand_num', type=int, default=3, help='每条 QA 大模型扩展问题数')
    parser.add_argument('--keep_original', default='true', help='是否保留原始数据 true/false')
    parser.add_argument('--augment_mode', default='llm', choices=['llm', 'rule', 'both'])
    parser.add_argument('--augment_methods', default=','.join(METHODS))
    parser.add_argument('--augment_num', type=int, default=1, help='每条规则增强数量')
    parser.add_argument('--augment_fields', default='instruction', help='增强字段 instruction/output')
    parser.add_argument('--synonym_dict', default='', help='同义词词典 JSON {词: [替换项,...]}')
    parser.add_argument('--homophone_dict', default='', help='近音字词典 JSON {词: [替换项,...]}')
    parser.add_argument('--insert_words', default='', help='可插入词（逗号分隔或 JSON 数组）')
    parser.add_argument('--replace_prob', type=float, default=0.3)
    parser.add_argument('--insert_prob', type=float, default=0.1)
    parser.add_argument('--swap_prob', type=float, default=0.1)
    parser.add_argument('--delete_prob', type=float, default=0.1)
    parser.add_argument('--random_seed', type=int, default=0, help='随机种子（0=不固定）')
    parser.add_argument('--api-url', default='')
    parser.add_argument('--api-key', default='')
    parser.add_argument('--model', default='')
    parser.add_argument('--llm-params', default='')
    args = parser.parse_args(argv)

    keep_original = bool_arg(args.keep_original, '--keep_original')
    methods = parse_methods(args.augment_methods)
    probs = parse_probs(args)
    synonym = load_dict(args.synonym_dict, '--synonym_dict')
    homophone = load_dict(args.homophone_dict, '--homophone_dict')
    insert_words = load_insert_words(args.insert_words)
    fields = parse_fields(args.augment_fields)
    rng = random.Random(args.random_seed or None)

    records = load_records(args.input)
    outputs = list(records) if keep_original else []
    if args.augment_mode in ('llm', 'both'):
        config = resolve_llm_config(args.api_url, args.api_key, args.model, args.llm_params)
        outputs.extend(expand_qa_pairs(config, records, args.expand_num))
    if args.augment_mode in ('rule', 'both'):
        for q, a in records:
            for _ in range(max(1, args.augment_num)):
                new_q, used = rule_augment_text(q, methods, synonym, homophone, insert_words, probs, rng)
                new_a = a
                if 'output' in fields:
                    new_a, _ = rule_augment_text(a, methods, synonym, homophone, insert_words, probs, rng)
                if new_q == q and new_a == a:
                    continue  # 本轮概率全部未命中，不产空样本
                outputs.append((new_q, new_a))

    write_text(args.output, json.dumps(assemble(outputs, args.format), ensure_ascii=False, indent=2))
    print('扩展完成: 原始 %d 条, 输出 %d 条 (%s) → %s'
          % (len(records), len(outputs), args.augment_mode, args.output))
    return 0


if __name__ == '__main__':
    run_cli(main)