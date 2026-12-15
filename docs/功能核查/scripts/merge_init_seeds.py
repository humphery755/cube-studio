#!/usr/bin/env python3
"""把历史仓库的 init 种子条目合并进当前仓库（current 条目零改动）。"""

import json
import sys

FILES = ('init-job-template.json', 'init-aihub.json', 'init-service.json')


def merge_dict(current, history):
    merged = dict(current)
    for key, value in history.items():
        if key not in merged:
            merged[key] = value
    return merged


def merge_list_by_uuid(current, history):
    for entry in current:
        if 'uuid' not in entry:
            raise ValueError(f'current 条目缺 uuid: {entry}')
    for entry in history:
        if 'uuid' not in entry:
            raise ValueError(f'history 条目缺 uuid: {entry}')
    current_uuids = [entry['uuid'] for entry in current]
    merged = list(current)
    for entry in history:
        if entry['uuid'] not in current_uuids:
            merged.append(entry)
    return merged


def load(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def dump(path, data):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write('\n')


def main():
    args = sys.argv[1:]
    if len(args) != 4 or args[0] != '--src' or args[2] != '--dst':
        raise SystemExit('usage: merge_init_seeds.py --src <history init dir> --dst <current init dir>')
    src_dir, dst_dir = args[1], args[3]
    for name in FILES:
        current = load(f'{dst_dir}/{name}')
        history = load(f'{src_dir}/{name}')
        if isinstance(current, dict):
            merged = merge_dict(current, history)
            added = len(merged) - len(current)
        else:
            merged = merge_list_by_uuid(current, history)
            added = len(merged) - len(current)
        dump(f'{dst_dir}/{name}', merged)
        print(f'{name}: {len(current)} + {added} = {len(merged)}')


if __name__ == '__main__':
    main()
