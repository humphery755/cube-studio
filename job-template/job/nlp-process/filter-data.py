# -*- coding: utf-8 -*-
"""nlp-filter-data：文档质量过滤。

逐文件按多项质量指标判定是否保留（任一不达标即丢弃，通过的才写出）：
字数/词数（jieba 分词）在范围内、字重复率/词重复率/特殊字符率/敏感词率不超阈值、
中文占比不低于阈值。敏感词表来自镜像内 keywords.txt。

官方注记：--perplexity 在官方实现中是死参（定义了但不参与过滤），自研版剔除。
"""
import argparse
import os
import re
import sys

import jieba

from common import iter_input_files, parse_range, write_text

CJK_RE = re.compile(r'[一-鿿]')
# 特殊字符：非字母数字、非 CJK、非空白的符号/标点
SPECIAL_RE = re.compile(r'[^\w\s一-鿿]')
KEYWORDS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'keywords.txt')
# 重复率按 n-gram 重复实例占比度量（自然文本远低于阈值，退化复读文本接近 1）
CHAR_NGRAM = 5
WORD_NGRAM = 2


def ngram_repetition(units, n):
    """重复实例占比：第二次及以上出现的 n-gram 实例数 / 全部 n-gram 实例数。"""
    if len(units) < n:
        return 0.0
    grams = [tuple(units[i:i + n]) for i in range(len(units) - n + 1)]
    seen, dup = set(), 0
    for gram in grams:
        if gram in seen:
            dup += 1
        else:
            seen.add(gram)
    return dup / len(grams)


def load_keywords(path=KEYWORDS_PATH):
    if not os.path.exists(path):
        raise ValueError('敏感词表不存在: %s（镜像内应包含 keywords.txt）' % path)
    with open(path, encoding='utf-8') as f:
        words = [line.strip() for line in f if line.strip() and not line.startswith('#')]
    if not words:
        raise ValueError('敏感词表 %s 为空' % path)
    return words


def text_metrics(text, keywords):
    """单文档质量指标。"""
    chars = [c for c in text if not c.isspace()]
    words = [w for w in jieba.cut(text) if w.strip()]
    char_total = len(chars)
    word_total = len(words)
    cjk_total = sum(1 for c in chars if CJK_RE.match(c))
    special_total = sum(1 for c in chars if SPECIAL_RE.match(c))
    sensitive_total = sum(text.count(word) * len(word) for word in keywords)
    return {
        'char_num': char_total,
        'word_num': word_total,
        'char_repetition_rate': ngram_repetition(chars, CHAR_NGRAM),
        'word_repetition_rate': ngram_repetition(words, WORD_NGRAM),
        'special_char_rate': special_total / char_total if char_total else 0.0,
        'sensitive_word_rate': sensitive_total / char_total if char_total else 0.0,
        'chinese_word_rate': cjk_total / char_total if char_total else 0.0,
    }


def filter_reason(metrics, limits):
    """返回首个不达标原因；全部达标返回 None。"""
    checks = [
        ('char_num', not (limits['char_num'][0] <= metrics['char_num'] <= limits['char_num'][1]),
         '字数 %d 不在 %s' % (metrics['char_num'], limits['char_num'])),
        ('word_num', not (limits['word_num'][0] <= metrics['word_num'] <= limits['word_num'][1]),
         '词数 %d 不在 %s' % (metrics['word_num'], limits['word_num'])),
        ('char_repetition_rate', metrics['char_repetition_rate'] > limits['char_repetition_rate'],
         '字重复率 %.4f 超过 %.4f' % (metrics['char_repetition_rate'], limits['char_repetition_rate'])),
        ('word_repetition_rate', metrics['word_repetition_rate'] > limits['word_repetition_rate'],
         '词重复率 %.4f 超过 %.4f' % (metrics['word_repetition_rate'], limits['word_repetition_rate'])),
        ('special_char_rate', metrics['special_char_rate'] > limits['special_char_rate'],
         '特殊字符率 %.4f 超过 %.4f' % (metrics['special_char_rate'], limits['special_char_rate'])),
        ('sensitive_word_rate', metrics['sensitive_word_rate'] > limits['sensitive_word_rate'],
         '敏感词率 %.4f 超过 %.4f' % (metrics['sensitive_word_rate'], limits['sensitive_word_rate'])),
        ('chinese_word_rate', metrics['chinese_word_rate'] < limits['chinese_word_rate'],
         '中文占比 %.4f 低于 %.4f' % (metrics['chinese_word_rate'], limits['chinese_word_rate'])),
    ]
    for _key, failed, reason in checks:
        if failed:
            return reason
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description='nlp-filter-data 文档质量过滤')
    parser.add_argument('--input_file_path', default='filter-input.txt', help='输入文件或目录')
    parser.add_argument('--save_file_path', default='result.txt', help='输出路径（多文件输入时视为输出目录）')
    parser.add_argument('--char_num', default='1-100000', help='字数范围（-/,/;/~ 分隔上下界）')
    parser.add_argument('--word_num', default='1-50000', help='词数范围（jieba 分词）')
    parser.add_argument('--char_repetition_rate', default='0.2', type=float, help='字重复率上限')
    parser.add_argument('--word_repetition_rate', default='0.4', type=float, help='词重复率上限')
    parser.add_argument('--special_char_rate', default='0.3', type=float, help='特殊字符率上限')
    parser.add_argument('--sensitive_word_rate', default='0.001', type=float, help='敏感词率上限')
    parser.add_argument('--chinese_word_rate', default='0.85', type=float, help='中文占比下限')
    args = parser.parse_args(argv)

    limits = {
        'char_num': parse_range(args.char_num, '--char_num'),
        'word_num': parse_range(args.word_num, '--word_num'),
        'char_repetition_rate': args.char_repetition_rate,
        'word_repetition_rate': args.word_repetition_rate,
        'special_char_rate': args.special_char_rate,
        'sensitive_word_rate': args.sensitive_word_rate,
        'chinese_word_rate': args.chinese_word_rate,
    }
    keywords = load_keywords()

    paths = iter_input_files(args.input_file_path)
    if len(paths) > 1:
        os.makedirs(args.save_file_path, exist_ok=True)
    kept, dropped = [], []
    for path in paths:
        with open(path, encoding='utf-8') as f:
            text = f.read()
        reason = filter_reason(text_metrics(text, keywords), limits)
        if reason:
            dropped.append((os.path.basename(path), reason))
            continue
        target = (os.path.join(args.save_file_path, os.path.basename(path))
                  if len(paths) > 1 else args.save_file_path)
        write_text(target, text)
        kept.append(target)
    for name, reason in dropped:
        print('丢弃 %s: %s' % (name, reason))
    print('过滤完成: 输入 %d 文件, 保留 %d, 丢弃 %d' % (len(paths), len(kept), len(dropped)))
    if not kept and paths:
        print('全部文档未通过质量过滤', file=sys.stderr)
    return 0


if __name__ == '__main__':
    from common import run_cli
    run_cli(main)
