"""运行上下文：变量替换、预览/进度落盘、节点日志与告警记录。

预览目录约定：{results_root}/{pipeline_id}/{run_id}/{task_id}/preview.json，
默认 results_root=/pipeline_results（容器内 hostPath 挂载点）。
"""
import datetime
import json
import os

import preview

RESULTS_ROOT = '/pipeline_results'


def _parse_now(now_ts):
    if now_ts is None or str(now_ts).strip() == '':
        return datetime.datetime.now()
    text = str(now_ts).strip()
    if text.isdigit():
        return datetime.datetime.fromtimestamp(int(text))
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d'):
        try:
            return datetime.datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError('NOW_TS 无法解析: %r' % (now_ts,))


class Context:
    def __init__(self, pipeline_id, pipeline_name='', run_id='', creator='',
                 project_name='', now_ts=None, results_root=None, pipeline_config=None):
        self.pipeline_id = str(pipeline_id)
        self.pipeline_name = pipeline_name or ''
        self.run_id = str(run_id)
        self.creator = creator or ''
        self.project_name = project_name or ''
        self.pipeline_config = pipeline_config or {}
        self.results_root = results_root or os.environ.get('PIPELINE_RESULTS_ROOT') or RESULTS_ROOT
        self.now = _parse_now(now_ts)
        self.base_dir = os.path.join(self.results_root, self.pipeline_id, self.run_id)
        os.makedirs(self.base_dir, exist_ok=True)

    def variables(self):
        return {
            '${YYYY}': self.now.strftime('%Y'),
            '${YYYYMM}': self.now.strftime('%Y%m'),
            '${YYYYMMDD}': self.now.strftime('%Y%m%d'),
            '${YYYYMMDDHH}': self.now.strftime('%Y%m%d%H'),
            '${RUN_ID}': self.run_id,
            '${PIPELINE_ID}': self.pipeline_id,
            '${PIPELINE_NAME}': self.pipeline_name,
            '${CREATOR}': self.creator,
            '${PROJECT_NAME}': self.project_name,
        }

    def render(self, value):
        if isinstance(value, str):
            text = value
            for key, replacement in self.variables().items():
                text = text.replace(key, replacement)
            return text
        if isinstance(value, list):
            return [self.render(item) for item in value]
        if isinstance(value, dict):
            return {key: self.render(item) for key, item in value.items()}
        return value

    def task_dir(self, task_id):
        path = os.path.join(self.base_dir, str(task_id))
        os.makedirs(path, exist_ok=True)
        return path

    def write_preview(self, task_id, value):
        path = os.path.join(self.task_dir(task_id), 'preview.json')
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump(preview.to_preview(value), handle, ensure_ascii=False, indent=2)
        return path

    def log(self, task_id, message):
        path = os.path.join(self.task_dir(task_id), 'node.log')
        stamp = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        lines = str(message).splitlines() or ['']
        with open(path, 'a', encoding='utf-8') as handle:
            for line in lines:
                handle.write('[%s] %s\n' % (stamp, line))
        return path

    def alert(self, level, message, user='', task_id=''):
        path = os.path.join(self.base_dir, 'alerts.jsonl')
        record = {
            'level': level,
            'message': message,
            'user': user,
            'task_id': task_id,
            'time': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        }
        with open(path, 'a', encoding='utf-8') as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + '\n')
        return path

    def write_progress(self, statuses):
        path = os.path.join(self.base_dir, 'progress.json')
        payload = {
            'pipeline_id': self.pipeline_id,
            'run_id': self.run_id,
            'statuses': dict(statuses),
            'updated_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        }
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        return path
