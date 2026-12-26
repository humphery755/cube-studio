# -*- coding: utf-8 -*-
"""nlp-replace-private-data：隐私/敏感信息替换。

逐文件（或目录递归）替换：email→PI:EMAIL、IPv4/IPv6→PI:IP、数字串
（16/11 位、32 位十六进制、4 位、其余纯数字）→PI:NUMBER，以及自定义词替换。
空文件跳过不保留。
"""
import argparse
import os
import re
import sys

from common import bool_arg, iter_input_files, write_text

EMAIL_RE = re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b')
IPV4_RE = re.compile(r'\b(?:\d{1,3}\.){3}\d{1,3}\b')
IPV6_RE = re.compile(r'\b(?:[0-9a-fA-F]{1,4}:){2,7}[0-9a-fA-F]{0,4}\b')
NUM_16 = re.compile(r'\b\d{16}\b')
NUM_11 = re.compile(r'\b\d{11}\b')
HEX_32 = re.compile(r'\b[0-9a-fA-F]{32}\b')
NUM_4 = re.compile(r'\b\d{4}\b')
NUM_ANY = re.compile(r'\b\d+\b')


def parse_spec_words(raw):
    """`旧:新` 多组（`,`/`;` 分隔），旧为正则。非法条目显式报错。"""
    if not raw:
        return []
    pairs = []
    for item in re.split(r'[,;]', raw):
        item = item.strip()
        if not item:
            continue
        if ':' not in item:
            raise ValueError('--replace_spec_word 条目期望 `旧:新`，当前: %r' % item)
        pattern, replacement = item.split(':', 1)
        if not pattern.strip():
            raise ValueError('--replace_spec_word 的旧词为空: %r' % item)
        try:
            compiled = re.compile(pattern.strip())
        except re.error as e:
            raise ValueError('--replace_spec_word 旧词 %r 不是合法正则: %s' % (pattern.strip(), e))
        pairs.append((compiled, replacement))
    return pairs


def replace_text(text, args):
    """对整段文本做隐私替换，返回替换后的文本与命中计数 dict。"""
    counts = {'email': 0, 'ip': 0, 'number': 0, 'spec_word': 0}
    if bool_arg(args.replace_email, '--replace_email'):
        counts['email'] += len(EMAIL_RE.findall(text))
        text = EMAIL_RE.sub('PI:EMAIL', text)
    if bool_arg(args.replace_ip, '--replace_ip'):
        counts['ip'] += len(IPV6_RE.findall(text)) + len(IPV4_RE.findall(text))
        text = IPV6_RE.sub('PI:IP', text)
        text = IPV4_RE.sub('PI:IP', text)
    if bool_arg(args.replace_number, '--replace_number'):
        for pattern in (NUM_16, NUM_11, HEX_32, NUM_4, NUM_ANY):
            counts['number'] += len(pattern.findall(text))
            text = pattern.sub('PI:NUMBER', text)
    for pattern, replacement in args.spec_pairs:
        counts['spec_word'] += len(pattern.findall(text))
        text = pattern.sub(replacement, text)
    return text, counts


def main(argv=None):
    parser = argparse.ArgumentParser(description='nlp-replace-private-data 隐私替换')
    parser.add_argument('--input_file_path', default='replace-input.txt', help='输入文件或目录')
    parser.add_argument('--save_file_path', default='result.txt', help='输出路径（目录输入时写到该路径目录下）')
    parser.add_argument('--replace_email', default='false', help='true 时替换邮箱为 PI:EMAIL')
    parser.add_argument('--replace_ip', default='false', help='true 时替换 IPv4/IPv6 为 PI:IP')
    parser.add_argument('--replace_number', default='false', help='true 时替换数字串为 PI:NUMBER')
    parser.add_argument('--replace_spec_word', default='', help='自定义替换 `旧:新` 多组用逗号/分号分隔')
    args = parser.parse_args(argv)

    for key in ('replace_email', 'replace_ip', 'replace_number'):
        bool_arg(getattr(args, key), '--%s' % key)
    args.spec_pairs = parse_spec_words(args.replace_spec_word)

    paths = iter_input_files(args.input_file_path)
    if len(paths) > 1:
        os.makedirs(args.save_file_path, exist_ok=True)
    written, total = [], {}
    for path in paths:
        with open(path, encoding='utf-8') as f:
            content = f.read()
        if content.strip() == '':
            # 空文件跳过不保留
            continue
        replaced, counts = replace_text(content, args)
        for key, value in counts.items():
            total[key] = total.get(key, 0) + value
        target = (os.path.join(args.save_file_path, os.path.basename(path))
                  if len(paths) > 1 else args.save_file_path)
        write_text(target, replaced)
        written.append(target)
    print('替换完成: 输入 %d 文件, 输出 %d 文件, 邮箱 %d, IP %d, 数字 %d, 自定义词 %d'
          % (len(paths), len(written), total.get('email', 0), total.get('ip', 0),
             total.get('number', 0), total.get('spec_word', 0)))
    return 0


if __name__ == '__main__':
    from common import run_cli
    run_cli(main)