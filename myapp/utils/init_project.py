"""init-project 种子条目的解析与校验（供 cli init 装载项目组/模板分组）。"""

import json

ALLOWED_TYPES = ('org', 'job-template', 'model')


def normalize_project_entries(entries):
    result = []
    for entry in entries:
        if not isinstance(entry, dict):
            entry = json.loads(entry)
        name = entry.get('name')
        project_type = entry.get('type')
        if not name:
            raise ValueError(f'init-project 条目缺 name: {entry}')
        if project_type not in ALLOWED_TYPES:
            raise ValueError(f'init-project 条目 type 非法（仅允许 {ALLOWED_TYPES}）: {entry}')
        result.append({
            'name': name,
            'describe': entry.get('describe', ''),
            'type': project_type,
            'expand': entry.get('expand') or {},
        })
    return result
