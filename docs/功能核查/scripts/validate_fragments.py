#!/usr/bin/env python3
"""校验核查片段对 items.json 的覆盖完整性与证据真实性。"""

import json
import os
import sys

FIELDS = {'id', 'group', 'row', 'li_text', 'underline', 'understanding',
          'verdict', 'evidence', 'missing', 'search_log', 'markers', 'notes'}
VERDICTS = {'implemented', 'partial', 'missing', 'external', 'unverifiable'}
AREA_TOKENS = ['views', 'models', 'init', 'tasks', 'utils', 'tools', 'migrations',
               'security', 'config.py', '__init__.py', 'cli.py', 'frontend', 'vision',
               'visionplus', 'example', 'job-template', 'images', 'install']


def check_evidence(ev, repo_root):
    if not isinstance(ev, dict):
        return False
    file_rel, line, quote = ev.get('file'), ev.get('line'), ev.get('quote')
    if not isinstance(file_rel, str) or not isinstance(line, int):
        return False
    if not isinstance(quote, str) or not quote.strip():
        return False
    path = os.path.join(repo_root, file_rel)
    if not os.path.isfile(path):
        return False
    with open(path, encoding='utf-8', errors='replace') as f:
        lines = f.read().splitlines()
    if line < 1 or line > len(lines):
        return False
    return quote.strip() in lines[line - 1]


def validate(items, fragments, repo_root):
    violations = []
    items_by_id = {item['id']: item for item in items}
    seen = {}
    for fragment in fragments:
        for entry in fragment:
            eid = entry.get('id')
            if eid not in items_by_id:
                violations.append(f'UNEXPECTED_ID:{eid}')
                continue
            if eid in seen:
                violations.append(f'DUPLICATE_ID:{eid}')
            seen[eid] = entry
            item = items_by_id[eid]
            if set(entry) != FIELDS:
                violations.append(f'BAD_FIELDS:{eid}')
            for field in ('group', 'row', 'li_text', 'underline'):
                if entry.get(field) != item[field]:
                    violations.append(f'FIELD_MISMATCH:{eid}:{field}')
            if not isinstance(entry.get('understanding'), str) or not entry['understanding'].strip():
                violations.append(f'EMPTY_UNDERSTANDING:{eid}')
            verdict = entry.get('verdict')
            if verdict not in VERDICTS:
                violations.append(f'BAD_VERDICT:{eid}')
            evidence = entry.get('evidence') or []
            if verdict in ('implemented', 'partial', 'external') and not evidence:
                violations.append(f'NO_EVIDENCE:{eid}')
            for ev in evidence:
                if not check_evidence(ev, repo_root):
                    violations.append(f'BAD_EVIDENCE:{eid}')
            if verdict == 'partial' and not [m for m in (entry.get('missing') or []) if str(m).strip()]:
                violations.append(f'PARTIAL_NO_MISSING:{eid}')
            if verdict == 'missing':
                log = [s for s in (entry.get('search_log') or []) if str(s).strip()]
                if len(log) < 3:
                    violations.append(f'MISSING_NO_SEARCHLOG:{eid}')
                else:
                    text = ' '.join(log).lower()
                    covered = sum(1 for token in AREA_TOKENS if token in text)
                    if covered < 4:
                        violations.append(f'SEARCHLOG_COVERAGE:{eid}')
    for eid in items_by_id:
        if eid not in seen:
            violations.append(f'MISSING_ID:{eid}')
    return violations


def main():
    args = sys.argv[1:]
    items_path = repo_root = None
    frag_paths = []
    i = 0
    while i < len(args):
        if args[i] == '--items':
            items_path = args[i + 1]
            i += 2
        elif args[i] == '--repo':
            repo_root = args[i + 1]
            i += 2
        else:
            frag_paths.append(args[i])
            i += 1
    if not items_path or not repo_root or not frag_paths:
        raise SystemExit('usage: validate_fragments.py --items items.json --repo root frag1.json [frag2.json ...]')

    with open(items_path, encoding='utf-8') as f:
        items = json.load(f)
    fragments = []
    for path in frag_paths:
        with open(path, encoding='utf-8') as f:
            fragments.append(json.load(f))

    violations = validate(items, fragments, repo_root)
    print(json.dumps({'ok': not violations, 'items': len(items), 'violations': violations},
                     ensure_ascii=False, indent=2))
    sys.exit(0 if not violations else 1)


if __name__ == '__main__':
    main()
