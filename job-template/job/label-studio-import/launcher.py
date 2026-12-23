"""Label Studio 标注数据导入导出算子。

--mode import：读本地数据集文件（JSONL/CSV/图片清单）构造任务并导入 LS 项目；
--mode export：校验项目可用格式并导出标注数据落盘（dataset path 语义）。
错误语义：401=Token 无效、404=项目不存在、连接失败=不可达——显式消息+非零退出。
"""
import argparse
import csv
import json
import os
import sys

import requests

# import 查询参数显式要求返回 task_ids（LS 源码 data_import/api.py:166/380）
IMPORT_URL_TMPL = '%s/api/projects/%s/import?return_task_ids=true'


def detect_format(path):
    """按扩展名判定输入形态：.jsonl/.json→JSON，.csv/.txt→CSV（含图片清单）。"""
    ext = os.path.splitext(path)[1].lower()
    if ext in ('.jsonl', '.json'):
        return 'JSON'
    if ext in ('.csv', '.txt'):
        return 'CSV'
    raise ValueError('无法按扩展名判定输入格式（%s），请显式指定 --format' % path)


def build_tasks_from_file(path, fmt):
    """构造 Label Studio 任务数组：JSONL 每行一任务、CSV 表头映射 data、图片清单映射 image。"""
    fmt = detect_format(path) if fmt == 'auto' else fmt
    tasks = []
    if fmt == 'JSON':
        with open(path, encoding='utf-8') as f:
            for lineno, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError as e:
                    raise ValueError('第 %d 行不是合法 JSON: %s' % (lineno, e))
                tasks.append(obj if 'data' in obj else {'data': obj})
    else:
        with open(path, encoding='utf-8') as f:
            raw_lines = [ln.strip() for ln in f if ln.strip()]
        if raw_lines and all(ln.startswith(('http', '/')) for ln in raw_lines):
            # 图片清单：每行一个路径（http(s) 或 /mnt 本地路径）
            tasks = [{'data': {'image': ln}} for ln in raw_lines]
        else:
            with open(path, encoding='utf-8') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    data = {k: v for k, v in row.items() if k}
                    # 单列且值为路径 → 图片任务
                    if len(data) == 1 and next(iter(data.values())).startswith(('http', '/')):
                        tasks.append({'data': {'image': next(iter(data.values())).strip()}})
                    else:
                        tasks.append({'data': data})
    if not tasks:
        raise ValueError('输入文件没有可导入的任务: %s' % path)
    return tasks


def _fail(message):
    print('错误: %s' % message, file=sys.stderr)
    sys.exit(1)


def _http_error(resp, action):
    """LS 响应非 2xx 的显式错误消息（401/404 与其余分层）。"""
    if resp.status_code == 401:
        _fail('%s失败: Token 无效或无权限（HTTP 401）' % action)
    if resp.status_code == 404:
        _fail('%s失败: 项目不存在（HTTP 404）' % action)
    _fail('%s失败: HTTP %s %s' % (action, resp.status_code, resp.text[:300]))


def run_import(args):
    """导入任务并校验响应（task_ids 非空），失败非零退出。"""
    tasks = build_tasks_from_file(args.dataset_path, args.format)
    url = IMPORT_URL_TMPL % (args.label_studio_host.rstrip('/'), args.project_id)
    try:
        resp = requests.post(url, headers={'Authorization': 'Token %s' % args.token},
                             json=tasks, timeout=60)
    except (requests.ConnectionError, requests.Timeout) as e:
        _fail('Label Studio 不可达（%s）: %s' % (args.label_studio_host, e))
    if resp.status_code // 100 != 2:
        _http_error(resp, '导入')
    body = resp.json()
    task_ids = body.get('task_ids') if isinstance(body, dict) else None
    if not task_ids:
        _fail('导入响应缺少 task_ids（响应: %s），导入未生效' % str(body)[:300])
    print('导入成功: %d 个任务（task_ids: %s）' % (len(task_ids), task_ids))
    return task_ids


def _str2bool(value):
    return str(value).lower() in ('true', '1', 'yes', 'y')


def run_export(args):
    """校验项目可用格式后导出落盘；only_annotated=false 时显式带 download_all_tasks=true。"""
    host = args.label_studio_host.rstrip('/')
    base = '%s/api/projects/%s' % (host, args.project_id)
    headers = {'Authorization': 'Token %s' % args.token}
    try:
        resp = requests.get('%s/export/formats' % base, headers=headers, timeout=30)
    except (requests.ConnectionError, requests.Timeout) as e:
        _fail('Label Studio 不可达（%s）: %s' % (args.label_studio_host, e))
    if resp.status_code // 100 != 2:
        _http_error(resp, '查询导出格式')
    payload = resp.json()
    # formats 端点返回裸数组（实例实测）；兼容 dict 包装形态
    formats = payload if isinstance(payload, list) else payload.get('formats', [])
    available = [f.get('name') for f in formats]
    if args.export_format not in available:
        _fail('导出格式 %s 不在项目可用清单（可用: %s）' % (args.export_format, available))
    export_url = '%s/export?exportType=%s' % (base, args.export_format)
    # LS 默认只导已标注任务（download_all_tasks=False）；仅导全部时显式打开
    if not _str2bool(args.only_annotated):
        export_url += '&download_all_tasks=true'
    try:
        resp = requests.get(export_url, headers=headers, timeout=120)
    except (requests.ConnectionError, requests.Timeout) as e:
        _fail('Label Studio 不可达（%s）: %s' % (args.label_studio_host, e))
    if resp.status_code // 100 != 2:
        _http_error(resp, '导出')
    if not resp.content:
        _fail('导出内容为空（项目可能没有可导出的已标注任务；如需含未标注任务请置 --only_annotated false）')
    save_dir = os.path.dirname(args.save_path)
    if save_dir:
        os.makedirs(save_dir, exist_ok=True)
    with open(args.save_path, 'wb') as f:
        f.write(resp.content)
    print('导出成功: %s（%d 字节）' % (args.save_path, len(resp.content)))
    return args.save_path


if __name__ == '__main__':
    parser = argparse.ArgumentParser('Label Studio 标注数据导入导出')
    parser.add_argument('--mode', required=True, choices=['import', 'export'], help='模式')
    parser.add_argument('--label_studio_host', required=True, help='Label Studio 地址')
    parser.add_argument('--token', required=True, help='API Token')
    parser.add_argument('--project_id', type=int, required=True, help='项目 id')
    parser.add_argument('--dataset_path', default='', help='import：本地数据集文件路径')
    parser.add_argument('--format', default='auto', choices=['auto', 'JSON', 'CSV'], help='import：输入格式')
    parser.add_argument('--export_format', default='JSON', help='export：导出格式')
    parser.add_argument('--only_annotated', default='true', help='export：仅导出已标注任务')
    parser.add_argument('--save_path', default='', help='export：落盘路径')
    args = parser.parse_args()
    if args.mode == 'import':
        run_import(args)
    else:
        run_export(args)
