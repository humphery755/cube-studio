# -*- coding: utf-8 -*-
"""nlp-clean-data：文本清洗（官方参数表 24 参数）。

基础字符清理（不可见字符/空格规范/乱码/繁转简）+ 页面要素清理（HTML/XML/emoji/话题标签）
+ 格式规范（半全角/日期数值）+ 去重（行/段/文件 × 文件/数据集）+ 规则校验与异常剔除
+ 数值噪声处理（binning/regression）+ 缺失值策略（keep/remove/fill），可输出清理报告 JSON。

记录（record）口径：文件内按行切分，空行分段。输入可为文件或目录（目录递归处理）。
"""
import argparse
import json
import os
import re
import sys

from opencc import OpenCC

from common import bool_arg, iter_input_files, write_text

# 不可见字符（保留 \t \n）、乱码占位与变宽选择符
INVISIBLE_RE = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\x7f​‎‏﻿￾]')
GARBLED_RE = re.compile('�')
EMOJI_RE = re.compile(
    '[\U0001f300-\U0001f9ff\U00002700-\U000027bf\U00002600-\U000026ff\U0001faf0-\U0001faff️]')
TOPIC_RE = re.compile(r'#[^#\n]{1,30}#|#[A-Za-z_][A-Za-z0-9_]*')
TAG_RE = re.compile(r'<[^<>\n]{1,200}>')
NUMBER_RE = re.compile(r'-?\d+(?:\.\d+)?')

BOOL_KEYS = ('remove_invisible_char', 'standard_spaces', 'remove_garbled_char',
             'traditional_to_simplified', 'remove_page_identifiers', 'remove_emoticons',
             'remove_topic_tags', 'normalize_formats', 'validate_numeric_content',
             'remove_duplicates', 'drop_invalid_records')


def normalize_formats(text):
    """半全角规范（全角 ASCII 区→半角）+ 日期规范（YYYY年M月D日 等多格式→ YYYY-MM-DD）。"""
    out = []
    for ch in text:
        code = ord(ch)
        if code == 0x3000:
            out.append(' ')
        elif 0xff01 <= code <= 0xff5e:
            out.append(chr(code - 0xfee0))
        else:
            out.append(ch)
    text = ''.join(out)
    text = re.sub(r'(\d{4})[年/\-.](\d{1,2})[月/\-.](\d{1,2})日?',
                  lambda m: '%s-%02d-%02d' % (m.group(1), int(m.group(2)), int(m.group(3))), text)
    return text


def char_level_clean(text, args):
    """字符级清理：按开关逐项应用（开关值非法显式报错）。"""
    if bool_arg(args.remove_invisible_char, '--remove_invisible_char'):
        text = INVISIBLE_RE.sub('', text)
    if bool_arg(args.standard_spaces, '--standard_spaces'):
        text = re.sub(r'[ \t]+', ' ', text)
        text = re.sub(r' ?\n ?', '\n', text)
    if bool_arg(args.remove_garbled_char, '--remove_garbled_char'):
        text = GARBLED_RE.sub('', text)
    if bool_arg(args.traditional_to_simplified, '--traditional_to_simplified'):
        text = OpenCC('t2s').convert(text)
    if bool_arg(args.remove_page_identifiers, '--remove_page_identifiers'):
        text = TAG_RE.sub(' ', text)
    if bool_arg(args.remove_emoticons, '--remove_emoticons'):
        text = EMOJI_RE.sub('', text)
    if bool_arg(args.remove_topic_tags, '--remove_topic_tags'):
        text = TOPIC_RE.sub('', text)
    if bool_arg(args.normalize_formats, '--normalize_formats'):
        text = normalize_formats(text)
    return text


def load_validation_rules(raw):
    """规则 JSON：[\"正则\", ...] 或 [{\"pattern\": ...}, ...]，空=不校验。"""
    if not raw:
        return []
    try:
        rules = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError('--validation_rules 不是合法 JSON: %s' % e)
    if not isinstance(rules, list):
        raise ValueError('--validation_rules 期望 JSON 数组，当前: %s' % type(rules).__name__)
    compiled = []
    for rule in rules:
        if isinstance(rule, str):
            compiled.append(re.compile(rule))
        elif isinstance(rule, dict) and isinstance(rule.get('pattern'), str):
            compiled.append(re.compile(rule['pattern']))
        else:
            raise ValueError('--validation_rules 条目期望 正则字符串 或 {\"pattern\": ...}: %r' % (rule,))
    return compiled


def numeric_noise_fix(numbers, method, bin_count, threshold):
    """数值噪声：binning（箱内均值回填）或 regression（线性拟合回填）。

    返回 (修正后序列, 修正个数)；样本 <2 或 method=none 原样返回。
    """
    if method == 'none' or len(numbers) < 2:
        return numbers, 0
    if method == 'binning':
        if bin_count <= 0:
            raise ValueError('--bin_count 期望正整数，当前: %r' % bin_count)
        lo, hi = min(numbers), max(numbers)
        width = (hi - lo) / bin_count if hi > lo else 1.0
        bin_of = lambda v: min(int((v - lo) / width), bin_count - 1)
        out, fixed = [], 0
        for v in numbers:
            same_bin = [x for x in numbers if bin_of(x) == bin_of(v)]
            mean = sum(same_bin) / len(same_bin)
            fixed += abs(mean - v) > threshold
            out.append(round(mean, 6))
        return out, fixed
    if method == 'regression':
        xs = list(range(len(numbers)))
        n = len(numbers)
        mx, my = sum(xs) / n, sum(numbers) / n
        denom = sum((x - mx) ** 2 for x in xs)
        slope = (sum((x - mx) * (y - my) for x, y in zip(xs, numbers)) / denom) if denom else 0.0
        intercept = my - slope * mx
        out, fixed = [], 0
        for x, y in zip(xs, numbers):
            fitted = slope * x + intercept
            fixed += abs(fitted - y) > threshold
            out.append(round(fitted, 6))
        return out, fixed
    raise ValueError('--noise_method 期望 none/binning/regression，当前: %r' % method)


def _fill_value(token, fill_dict_raw):
    if not fill_dict_raw:
        return None
    try:
        fill = json.loads(fill_dict_raw)
    except json.JSONDecodeError as e:
        raise ValueError('--fill_dict 不是合法 JSON: %s' % e)
    if isinstance(fill, dict):
        return fill.get(token, next(iter(fill.values())) if fill else None)
    if isinstance(fill, str):
        return fill
    raise ValueError('--fill_dict 期望 JSON 对象或字符串，当前: %s' % type(fill).__name__)


def clean_line(line, args, rules, drop_patterns, counters):
    """单条记录清洗 → 保留后的文本或 None（该行被丢弃）。"""
    cleaned = char_level_clean(line, args)
    if bool_arg(args.validate_numeric_content, '--validate_numeric_content'):
        if 'NaN' in cleaned or 'nan' in cleaned.split() or 'Infinity' in cleaned:
            counters['numeric_invalid'] += 1
            cleaned = re.sub(r'\b(?:NaN|nan|Infinity|-?inf(?:inity)?)\b', '', cleaned)
        numbers = [float(x) for x in NUMBER_RE.findall(cleaned)]
        if args.noise_method != 'none' and len(numbers) >= 2:
            fixed_values, fixed = numeric_noise_fix(
                numbers, args.noise_method, args.bin_count, args.noise_threshold)
            if fixed:
                counters['noise_fixed'] += fixed
                values = iter(fixed_values)
                cleaned = NUMBER_RE.sub(lambda _m: '%g' % next(values), cleaned)
    stripped = cleaned.strip()
    if stripped == '' or stripped in args.missing_tokens.split(','):
        counters['missing'] += 1
        if args.missing_strategy == 'keep':
            return cleaned
        if args.missing_strategy == 'remove':
            counters['dropped_missing'] += 1
            return None
        if args.missing_strategy == 'fill':
            fill = _fill_value(stripped, args.fill_dict)
            if fill is None:
                raise ValueError('--missing_strategy=fill 但 --fill_dict 未提供填充值')
            return fill
        raise ValueError('--missing_strategy 期望 keep/remove/fill，当前: %r' % args.missing_strategy)
    for pattern in drop_patterns:
        if pattern.search(cleaned):
            counters['invalid'] += 1
            if bool_arg(args.drop_invalid_records, '--drop_invalid_records'):
                return None
    for rule in rules:
        if not rule.search(cleaned):
            counters['invalid'] += 1
            if bool_arg(args.drop_invalid_records, '--drop_invalid_records'):
                return None
    return cleaned


def split_paragraphs(lines):
    """空行分段。"""
    paragraphs, current = [], []
    for line in lines:
        if line.strip():
            current.append(line)
        elif current:
            paragraphs.append(current)
            current = []
    if current:
        paragraphs.append(current)
    return paragraphs


def dedupe_lines(lines, counters):
    seen, out = set(), []
    for line in lines:
        key = line.strip()
        if key in seen:
            counters['duplicates'] += 1
            continue
        seen.add(key)
        out.append(line)
    return out


def dedupe_paragraphs(lines, counters):
    """段落级去重：整段文本相同的段落只保留首个。"""
    seen, out = set(), []
    for paragraph in split_paragraphs(lines):
        key = '\n'.join(paragraph).strip()
        if key in seen:
            counters['duplicates'] += 1
            continue
        seen.add(key)
        out.extend(paragraph)
        out.append('')
    while out and out[-1] == '':
        out.pop()
    return out


def clean_document(lines, args, rules, drop_patterns, counters):
    """单文件清洗：逐行清洗 → 去重（行/段）。"""
    kept = []
    for line in lines:
        cleaned = clean_line(line, args, rules, drop_patterns, counters)
        if cleaned is not None:
            kept.append(cleaned)
    if bool_arg(args.remove_duplicates, '--remove_duplicates'):
        if args.dedupe_unit == 'line':
            kept = dedupe_lines(kept, counters)
        elif args.dedupe_unit == 'paragraph':
            kept = dedupe_paragraphs(kept, counters)
    return kept


def main(argv=None):
    parser = argparse.ArgumentParser(description='nlp-clean-data 文本清洗')
    parser.add_argument('--input_file_path', default='clean-input.txt', help='输入文件或目录（目录递归）')
    parser.add_argument('--save_file_path', default='result.txt', help='输出路径（多文件输入时视为输出目录）')
    parser.add_argument('--remove_invisible_char', default='false')
    parser.add_argument('--standard_spaces', default='false')
    parser.add_argument('--remove_garbled_char', default='false')
    parser.add_argument('--traditional_to_simplified', default='false')
    parser.add_argument('--remove_page_identifiers', default='false')
    parser.add_argument('--remove_emoticons', default='false')
    parser.add_argument('--remove_topic_tags', default='false')
    parser.add_argument('--normalize_formats', default='false')
    parser.add_argument('--validate_numeric_content', default='false')
    parser.add_argument('--remove_duplicates', default='false')
    parser.add_argument('--dedupe_unit', default='line', choices=['line', 'paragraph', 'file'])
    parser.add_argument('--dedupe_scope', default='file', choices=['file', 'dataset'])
    parser.add_argument('--validation_rules', default='', help='规则 JSON 数组')
    parser.add_argument('--drop_patterns', default='', help='删除正则，逗号分隔')
    parser.add_argument('--drop_invalid_records', default='false')
    parser.add_argument('--noise_method', default='none', choices=['none', 'binning', 'regression'])
    parser.add_argument('--bin_count', default='5')
    parser.add_argument('--noise_threshold', default='3.0', type=float)
    parser.add_argument('--missing_strategy', default='keep', choices=['keep', 'remove', 'fill'])
    parser.add_argument('--missing_tokens', default='N/A,NULL,null,NaN,无,--,未知')
    parser.add_argument('--fill_dict', default='')
    parser.add_argument('--report_file_path', default='', help='清理报告 JSON 输出路径')
    args = parser.parse_args(argv)

    for key in BOOL_KEYS:
        bool_arg(getattr(args, key), '--%s' % key)
    if args.dedupe_unit == 'file' and args.dedupe_scope == 'file':
        raise ValueError('--dedupe_unit=file 需 --dedupe_scope=dataset（单文件内文件级去重无意义）')
    args.bin_count = int(args.bin_count)
    rules = load_validation_rules(args.validation_rules)
    drop_patterns = [re.compile(p) for p in args.drop_patterns.split(',') if p]
    counters = {'invalid': 0, 'missing': 0, 'dropped_missing': 0,
                'duplicates': 0, 'noise_fixed': 0, 'numeric_invalid': 0}

    paths = iter_input_files(args.input_file_path)
    documents = []
    for path in paths:
        with open(path, encoding='utf-8') as f:
            documents.append((path, f.read()))

    if args.dedupe_unit == 'file':
        # 文件级去重：dataset 范围下整文指纹相同只保留首个
        if bool_arg(args.remove_duplicates, '--remove_duplicates'):
            seen, deduped = set(), []
            for path, text in documents:
                text = char_level_clean(text, args)
                if text.strip() in seen:
                    counters['duplicates'] += 1
                    continue
                seen.add(text.strip())
                deduped.append((path, text))
            documents = deduped
        else:
            documents = [(path, char_level_clean(text, args)) for path, text in documents]
    else:
        cleaned_documents, fingerprints = [], set()
        for path, text in documents:
            kept = clean_document(text.splitlines(), args, rules, drop_patterns, counters)
            if args.dedupe_scope == 'dataset' and bool_arg(args.remove_duplicates, '--remove_duplicates'):
                # dataset 范围追加跨文件去重（file 范围仅在文件内）
                kept = [line for line in kept if line.strip() not in fingerprints
                        and not fingerprints.add(line.strip())]
            cleaned_documents.append((path, '\n'.join(kept)))
        documents = cleaned_documents

    if len(documents) > 1:
        os.makedirs(args.save_file_path, exist_ok=True)
        written = []
        for path, text in documents:
            target = os.path.join(args.save_file_path, os.path.basename(path))
            write_text(target, text)
            written.append(target)
    else:
        write_text(args.save_file_path, documents[0][1])
        written = [args.save_file_path]

    report = {
        'input_files': len(paths),
        'output_files': len(written),
        'invalid_records': counters['invalid'],
        'missing_tokens_seen': counters['missing'],
        'dropped_missing': counters['dropped_missing'],
        'duplicates_removed': counters['duplicates'],
        'numeric_noise_fixed': counters['noise_fixed'],
        'numeric_invalid': counters['numeric_invalid'],
    }
    if args.report_file_path:
        write_text(args.report_file_path, json.dumps(report, ensure_ascii=False, indent=2))
    print('清洗完成: 输入 %d 文件, 输出 %d 文件, 去重 %d, 异常 %d, 缺失 %d'
          % (len(paths), len(written), counters['duplicates'], counters['invalid'], counters['missing']))
    return 0


if __name__ == '__main__':
    from common import run_cli
    run_cli(main)
