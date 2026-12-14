#!/usr/bin/env python3
"""解析 README 功能清单为结构化条目清单。"""

import json
import re
import sys

TAG_RE = re.compile(r'<[^>]+>')


def strip_tags(html):
    return TAG_RE.sub('', html).strip()


def parse_feature_table(readme_path):
    with open(readme_path, encoding='utf-8') as f:
        lines = f.read().splitlines()

    start = None
    for i, line in enumerate(lines):
        if line.strip() == '# 功能清单':
            start = i + 1
            break
    if start is None:
        raise SystemExit('未找到「# 功能清单」章节')

    items = []
    data_rows = 0
    for i in range(start, len(lines)):
        line = lines[i].strip()
        if not line:
            continue
        if not line.startswith('|'):
            break
        cells = [c.strip() for c in line.strip('|').split('|')]
        if len(cells) < 3:
            continue
        if re.fullmatch(r'-+', cells[0]):
            continue
        if cells[0] == '模块分组':
            continue
        data_rows += 1
        group = strip_tags(cells[0].replace('<br>', '-'))
        row = strip_tags(cells[1].replace('<br>', ''))
        desc = '|'.join(cells[2:])
        for idx, chunk in enumerate(re.split(r'<li>', desc)[1:], 1):
            # README 存在未闭合 <li>（如 L27 首条），按开标签切分容错
            li_html = chunk.split('</li>')[0]
            text = strip_tags(li_html)
            if not text:
                continue
            if li_html.startswith('<u>'):
                underline = 'full'
            elif '<u>' in li_html:
                underline = 'partial'
            else:
                underline = 'none'
            items.append({
                'id': f'L{i + 1}-{idx}',
                'group': group,
                'row': row,
                'li_text': text,
                'underline': underline,
            })
    return items, data_rows


def compute_stats(items, data_rows):
    counts = {'full': 0, 'partial': 0, 'none': 0}
    groups = {}
    for item in items:
        counts[item['underline']] += 1
        groups[item['group']] = groups.get(item['group'], 0) + 1
    return {
        'data_rows': data_rows,
        'li_total': len(items),
        'underline_primary': counts['full'] + counts['partial'],
        'underline_secondary': counts['full'],
        'underline_partial': counts['partial'],
        'underline_none': counts['none'],
        'group_counts': groups,
    }


def render_markdown(items, stats, readme_path):
    lines = [
        '# 功能清单条目解析清单',
        '',
        f'- 来源：`{readme_path}`「功能清单」章节',
        '- 解析脚本：`docs/功能核查/scripts/parse_feature_list.py`',
        f'- 数据行：{stats["data_rows"]}',
        f'- 条目（li）总数：{stats["li_total"]}',
        f'- 下划线主变量（li 内含 `<u>`）：{stats["underline_primary"]}',
        f'- 下划线辅变量（li 以 `<u>` 开头）：{stats["underline_secondary"]}',
        f'- 部分下划线：{stats["underline_partial"]}',
        f'- 无下划线：{stats["underline_none"]}',
        '',
    ]
    groups = list(dict.fromkeys(item['group'] for item in items))
    for group in groups:
        group_items = [item for item in items if item['group'] == group]
        lines.append(f'## {group}（{len(group_items)} 条）')
        lines.append('')
        lines.append('| id | 条目 | 下划线 |')
        lines.append('| --- | --- | --- |')
        for item in group_items:
            text = item['li_text'].replace('|', '\\|')
            lines.append(f'| {item["id"]} | {text} | {item["underline"]} |')
        lines.append('')
    return '\n'.join(lines) + '\n'


def main():
    args = sys.argv[1:]
    if not args:
        raise SystemExit('usage: parse_feature_list.py README.md --out items.json [--md-out list.md]')
    readme_path = args[0]
    out_path = None
    md_out_path = None
    i = 1
    while i < len(args):
        if args[i] == '--out':
            out_path = args[i + 1]
            i += 2
        elif args[i] == '--md-out':
            md_out_path = args[i + 1]
            i += 2
        else:
            raise SystemExit(f'unknown argument: {args[i]}')

    items, data_rows = parse_feature_table(readme_path)
    stats = compute_stats(items, data_rows)
    print(json.dumps(stats, ensure_ascii=False, indent=2))

    if out_path:
        with open(out_path, 'w', encoding='utf-8') as f:
            json.dump(items, f, ensure_ascii=False, indent=2)
    if md_out_path:
        with open(md_out_path, 'w', encoding='utf-8') as f:
            f.write(render_markdown(items, stats, readme_path))


if __name__ == '__main__':
    main()
