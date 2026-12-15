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


def esc_html(value):
    # 防止引文中的 HTML 片段被 GFM 当标签吞掉
    return str(value).replace('<', '&lt;').replace('>', '&gt;')


def esc_table(value):
    return esc_html(value).replace('|', '\\|').replace('\n', ' ')


def esc_text(value):
    return esc_html(value).replace('\n', ' ')


def evidence_cells(entry):
    cells = [f'{ev["file"]}:{ev["line"]} — {ev["quote"]}' for ev in entry.get('evidence') or []]
    if entry['verdict'] == 'missing':
        cells += [f'检索: {s}' for s in entry.get('search_log') or []]
    if entry.get('notes'):
        cells.append(f'备注: {entry["notes"]}')
    return cells


COMMERCIAL_TOKENS = ('商业版', 'price', 'enterprise')


def has_commercial_marker(entry):
    return any(tok in marker for marker in entry.get('markers') or [] for tok in COMMERCIAL_TOKENS)


def write_summary(entries, out_dir):
    underlined = [e for e in entries if e['underline'] in ('full', 'partial')]
    not_underlined = [e for e in entries if e['underline'] == 'none']

    gap_a = [e for e in entries
             if e['verdict'] in ('missing', 'partial') and not has_commercial_marker(e)]
    gap_b = [e for e in entries if e['verdict'] == 'external' or has_commercial_marker(e)]

    def pct(numer, denom):
        return f'{numer / denom * 100:.1f}%' if denom else '-'

    lines = ['# 缺口清单', '',
             '> 静态核查，基于 cube-studio commit a00ac22。',
             '> 分类规则：A = 无"商业版"/price/enterprise 标记的 🔴/🟡 条目（开源版内缺口，需自行补齐）；'
             'B = 带上述标记或 🔗 仓库外对接 的条目（商业版/仓库外功能，列明标记与外部主体）。',
             '',
             f'## A 开源版内缺口（{len(gap_a)} 条）', '',
             '| id | 模块 | 条目 | 结论 | 缺失/说明 |',
             '| --- | --- | --- | --- | --- |']
    for e in gap_a:
        desc = '；'.join(e.get('missing') or [])
        if not desc:
            desc = e.get('notes') or e['li_text']
        lines.append(f'| {e["id"]} | {e["group"]} | {esc_table(e["li_text"])} | {VERDICT_MAP[e["verdict"]]} | {esc_table(desc)} |')
    lines += ['', f'## B 商业版或仓库外功能（{len(gap_b)} 条）', '',
              '| id | 模块 | 条目 | 结论 | 标记/外部主体 |',
              '| --- | --- | --- | --- | --- |']
    for e in gap_b:
        if e['verdict'] == 'external':
            subject = '外部：' + esc_table(e.get('notes') or '外部项目/镜像')
        else:
            subject = esc_table('；'.join(e.get('markers') or []))
        lines.append(f'| {e["id"]} | {e["group"]} | {esc_table(e["li_text"])} | {VERDICT_MAP[e["verdict"]]} | {subject} |')
    with open(os.path.join(out_dir, '03-缺口清单.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')

    verdict_order = ['implemented', 'partial', 'external', 'missing', 'unverifiable']
    counts = {v: sum(1 for e in entries if e['verdict'] == v) for v in verdict_order}
    classifiable = sum(counts[v] for v in ('implemented', 'partial', 'external', 'missing'))

    def row(label, group):
        cells = [str(sum(1 for e in group if e['verdict'] == v)) for v in ('implemented', 'partial', 'external', 'missing', 'unverifiable')]
        return f'| {label} | ' + ' | '.join(cells) + f' | {len(group)} |'

    miss_u = sum(1 for e in underlined if e['verdict'] == 'missing')
    miss_n = sum(1 for e in not_underlined if e['verdict'] == 'missing')
    cm_u = sum(1 for e in underlined if has_commercial_marker(e))
    cm_n = sum(1 for e in not_underlined if has_commercial_marker(e))

    rlines = ['# README 功能清单属实性报告', '',
              '> 静态核查，基于 cube-studio commit a00ac22（2026-12-03 单 commit 快照）。纯代码证据，不构成运行时验证。',
              '',
              '## 统计口径', '',
              f'- 条目总数：{len(entries)}',
              f'- 可判定条目（✅/🟡/🔗/🔴）：{classifiable}；无法静态核实（⚪）：{counts["unverifiable"]}',
              f'- 主分母 = 可判定条目 {classifiable} 条；另附全量 {len(entries)} 条分母的敏感性表',
              f'- 下划线主变量（li 内含 `<u>`）：{len(underlined)} 条；无下划线：{len(not_underlined)} 条',
              f'- 下划线辅变量（li 以 `<u>` 开头，full）：{sum(1 for e in entries if e["underline"] == "full")} 条；'
              f'部分下划线（partial）：{sum(1 for e in entries if e["underline"] == "partial")} 条',
              '',
              '## 结论分布', '',
              '| 结论 | 条目数 | 占比（可判定分母） |',
              '| --- | --- | --- |']
    for v in verdict_order:
        ratio = '—' if v == 'unverifiable' else pct(counts[v], classifiable)
        rlines.append(f'| {VERDICT_MAP[v]} | {counts[v]} | {ratio} |')
    rlines += ['',
               '## 下划线与结论交叉表（主变量）', '',
               '| 分组 | ✅ 已实现 | 🟡 部分实现 | 🔗 仓库外对接 | 🔴 未实现 | ⚪ 无法核实 | 合计 |',
               '| --- | --- | --- | --- | --- | --- | --- |',
               row('下划线（full+partial）', underlined),
               row('无下划线（none）', not_underlined),
               '',
               '## 下划线三态与结论明细', '',
               '| 状态 | ✅ | 🟡 | 🔗 | 🔴 | ⚪ | 合计 |',
               '| --- | --- | --- | --- | --- | --- | --- |']
    for state in ('full', 'partial', 'none'):
        group = [e for e in entries if e['underline'] == state]
        cells = [str(sum(1 for e in group if e['verdict'] == v)) for v in verdict_order]
        rlines.append(f'| {state} | ' + ' | '.join(cells) + f' | {len(group)} |')
    rlines += ['',
               '## 下划线与"商业版"标记一致性对照', '',
               '| 分组 | 含商业版/price/enterprise 标记 | 无标记 | 合计 |',
               '| --- | --- | --- | --- |',
               f'| 下划线 | {cm_u} | {len(underlined) - cm_u} | {len(underlined)} |',
               f'| 无下划线 | {cm_n} | {len(not_underlined) - cm_n} | {len(not_underlined)} |',
               '',
               '## 敏感性表（全量分母）', '',
               '| 口径 | 下划线 🔴 未实现占比 | 无下划线 🔴 未实现占比 |',
               '| --- | --- | --- |',
               f'| 可判定分母（🔴/{classifiable}） | {pct(miss_u, classifiable)} | {pct(miss_n, classifiable)} |',
               f'| 全量分母（🔴/{len(entries)}） | {pct(miss_u, len(entries))} | {pct(miss_n, len(entries))} |',
               '',
               '## 头条结论', '',
               f'- 下划线条目 {len(underlined)} 条中 🔴 未实现 {miss_u} 条（{pct(miss_u, len(underlined))}），'
               f'无下划线条目 {len(not_underlined)} 条中 🔴 未实现 {miss_n} 条（{pct(miss_n, len(not_underlined))}）。',
               f'- 下划线条目中 {cm_u} 条（{pct(cm_u, len(underlined))}）带"商业版"/price/enterprise 标记，'
               f'无下划线条目中仅 {cm_n} 条（{pct(cm_n, len(not_underlined))}）——下划线与"商业版"标记高度共线。',
               f'- 仓库外对接 🔗 共 {counts["external"]} 条；无法静态核实 ⚪ 共 {counts["unverifiable"]} 条。',
               '- 以上为描述性统计（相关/一致性），不构成因果结论。']
    with open(os.path.join(out_dir, '04-README属实性报告.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(rlines) + '\n')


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
            cells = '<br>'.join(esc_table(cell) for cell in evidence_cells(e))
            lines.append(
                f'| {e["id"]} | {VERDICT_MAP[e["verdict"]]} | {esc_table(e["li_text"])} | '
                f'{esc_table(e["understanding"])} | {cells} | {esc_table("；".join(e.get("markers") or []))} |')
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
            rlines.append(f'- **条目**：{esc_text(e["li_text"])}')
            behavior = esc_text(e['understanding'])
            if e.get('notes'):
                behavior += f'；{esc_text(e["notes"])}'
            rlines.append(f'- **行为**：{behavior}')
            rlines.append('- **实现链路**：')
            for ev in e.get('evidence') or []:
                rlines.append(f'  - `{ev["file"]}:{ev["line"]}` — {esc_text(ev["quote"])}')
            if e['verdict'] == 'partial' and e.get('missing'):
                rlines.append('- **缺失子项**：')
                for m in e['missing']:
                    rlines.append(f'  - {esc_text(m)}')
            if e.get('markers'):
                rlines.append(f'- **标记**：{esc_text("；".join(e["markers"]))}')
            rlines.append('')
        with open(os.path.join(reverse_dir, fname), 'w', encoding='utf-8') as f:
            f.write('\n'.join(rlines) + '\n')
        index_reverse.append(f'- [{fname}]({fname})（{len(reverse_items)} 条）')

    with open(os.path.join(table_dir, '00-索引.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(index_table) + '\n')
    with open(os.path.join(reverse_dir, '00-索引.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(index_reverse) + '\n')

    write_summary(entries, out_dir)
    print(f'generated: {len(entries)} items, {len(groups)} groups')


if __name__ == '__main__':
    main()
