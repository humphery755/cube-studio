#!/usr/bin/env python3
"""从冻结片段生成核对总表与逆向需求文档。"""

import glob
import json
import os
import sys

VERDICT_MAP = {
    'implemented': '✅ 已实现',
    'partial': '🟡 部分实现',
    'missing': '🔴 未实现',
    'external': '🔗 仓库外对接',
    'unverifiable': '⚪ 无法静态核实',
}


def esc(value):
    return str(value).replace('|', '\\|').replace('\n', ' ')


def evidence_cells(entry):
    cells = [f'{ev["file"]}:{ev["line"]} — {ev["quote"]}' for ev in entry.get('evidence') or []]
    if entry['verdict'] == 'missing':
        cells += [f'检索: {s}' for s in entry.get('search_log') or []]
    if entry.get('notes'):
        cells.append(f'备注: {entry["notes"]}')
    return cells


def main():
    args = sys.argv[1:]
    frag_dir = out_dir = None
    i = 0
    while i < len(args):
        if args[i] == '--fragments':
            frag_dir = args[i + 1]
            i += 2
        elif args[i] == '--out':
            out_dir = args[i + 1]
            i += 2
        else:
            raise SystemExit(f'unknown argument: {args[i]}')
    if not frag_dir or not out_dir:
        raise SystemExit('usage: generate_docs.py --fragments DIR --out OUTDIR')

    entries = []
    for path in sorted(glob.glob(os.path.join(frag_dir, '*.frozen.json'))):
        with open(path, encoding='utf-8') as f:
            entries.extend(json.load(f))
    entries.sort(key=lambda e: (int(e['id'][1:].split('-')[0]), int(e['id'].split('-')[1])))
    groups = list(dict.fromkeys(e['group'] for e in entries))

    table_dir = os.path.join(out_dir, '01-核对总表')
    reverse_dir = os.path.join(out_dir, '02-逆向需求文档')
    os.makedirs(table_dir, exist_ok=True)
    os.makedirs(reverse_dir, exist_ok=True)

    index_table = ['# 核对总表 索引', '', f'共 {len(entries)} 条，按模块分组拆分。', '']
    index_reverse = ['# 逆向需求文档 索引', '', '仅含 ✅ 已实现 / 🟡 部分实现 条目，按模块分组拆分。', '']

    for gi, group in enumerate(groups, 1):
        group_items = [e for e in entries if e['group'] == group]
        fname = f'{gi:02d}-{group}.md'

        lines = [f'# {group}（{len(group_items)} 条）', '',
                 '> 静态核查，基于 cube-studio commit a00ac22（2026-12-03 单 commit 快照）。证据为 `路径:行号` + 行内引文。',
                 '',
                 '| id | 结论 | 条目 | 理解口径 | 证据/检索记录 | 标记 |',
                 '| --- | --- | --- | --- | --- | --- |']
        for e in group_items:
            cells = '<br>'.join(esc(cell) for cell in evidence_cells(e))
            lines.append(
                f'| {e["id"]} | {VERDICT_MAP[e["verdict"]]} | {esc(e["li_text"])} | '
                f'{esc(e["understanding"])} | {cells} | {esc("；".join(e.get("markers") or []))} |')
        with open(os.path.join(table_dir, fname), 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')
        index_table.append(f'- [{fname}]({fname})（{len(group_items)} 条）')

        reverse_items = [e for e in group_items if e['verdict'] in ('implemented', 'partial')]
        if not reverse_items:
            index_reverse.append(f'- {group}：无 ✅/🟡 条目（不生成文件）')
            continue
        rlines = [f'# {group} 逆向需求（{len(reverse_items)} 条）', '']
        for e in reverse_items:
            rlines.append(f'### {e["id"]} {VERDICT_MAP[e["verdict"]]}')
            rlines.append('')
            rlines.append(f'- **条目**：{esc(e["li_text"])}')
            behavior = esc(e['understanding'])
            if e.get('notes'):
                behavior += f'；{esc(e["notes"])}'
            rlines.append(f'- **行为**：{behavior}')
            rlines.append('- **实现链路**：')
            for ev in e.get('evidence') or []:
                rlines.append(f'  - `{ev["file"]}:{ev["line"]}` — {esc(ev["quote"])}')
            if e['verdict'] == 'partial' and e.get('missing'):
                rlines.append('- **缺失子项**：')
                for m in e['missing']:
                    rlines.append(f'  - {esc(m)}')
            if e.get('markers'):
                rlines.append(f'- **标记**：{esc("；".join(e["markers"]))}')
            rlines.append('')
        with open(os.path.join(reverse_dir, fname), 'w', encoding='utf-8') as f:
            f.write('\n'.join(rlines) + '\n')
        index_reverse.append(f'- [{fname}]({fname})（{len(reverse_items)} 条）')

    with open(os.path.join(table_dir, '00-索引.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(index_table) + '\n')
    with open(os.path.join(reverse_dir, '00-索引.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(index_reverse) + '\n')
    print(f'generated: {len(entries)} items, {len(groups)} groups')


if __name__ == '__main__':
    main()
