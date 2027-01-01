"""计量聚合（OpenCost allocation 适配层）：按用户/项目/日期/本月汇总资源小时与成本。

计量与单价由 OpenCost 承担，本模块只读取 allocation 行并归类汇总（不本地计价）。
pod 归属用户/项目取自 pod 标签：run-rtx/pipeline-rtx/run-username/pipeline-username/user → 用户；
labels.project / labels.org → 项目组。
"""
import datetime

from myapp.utils.billing import opencost

# 平台账单自然日按东八区（与 py_k8s.pod_model2dict 的 +8h 口径一致）
BILL_TZ = datetime.timezone(datetime.timedelta(hours=8))
TIME_FORMAT = '%Y-%m-%d %H:%M:%S'
RFC3339_FORMAT = '%Y-%m-%dT%H:%M:%SZ'
USER_LABEL_KEYS = ('run-rtx', 'pipeline-rtx', 'run-username', 'pipeline-username', 'user', 'rtx-user', 'username')
POD_AGGREGATE = 'cluster,namespace,pod'


def row_username(row):
    """allocation 行归属用户名（按平台 pod 标签优先级）。"""
    labels = row.get('labels') or {}
    for key in USER_LABEL_KEYS:
        value = labels.get(key)
        if value:
            return value
    return ''


def row_project(row):
    """allocation 行归属项目组名：labels.project / labels.org。"""
    labels = row.get('labels') or {}
    return labels.get('project', '') or labels.get('org', '')


def day_window_rfc3339(date_str):
    """自然日 [00:00, 次日 00:00) 东八区 → OpenCost window 参数 "start,end"（UTC RFC3339）。"""
    day = datetime.datetime.strptime(date_str, '%Y-%m-%d').replace(tzinfo=BILL_TZ)
    start = day.astimezone(datetime.timezone.utc)
    end = (day + datetime.timedelta(days=1)).astimezone(datetime.timezone.utc)
    return '%s,%s' % (start.strftime(RFC3339_FORMAT), end.strftime(RFC3339_FORMAT))


def month_window_rfc3339(now=None):
    """本自然月截至当前（东八区）→ OpenCost window 参数 "start,end"。"""
    now = now or datetime.datetime.now(BILL_TZ)
    if now.tzinfo is None:
        now = now.replace(tzinfo=BILL_TZ)
    local = now.astimezone(BILL_TZ)
    month_start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    start = month_start.astimezone(datetime.timezone.utc)
    end = local.astimezone(datetime.timezone.utc)
    return '%s,%s' % (start.strftime(RFC3339_FORMAT), end.strftime(RFC3339_FORMAT))


def pod_rows(window):
    """OpenCost 按 pod 聚合的 allocation 行 + user/project/pod_type 归属字段。"""
    rows = opencost.allocation_rows(window, aggregate=POD_AGGREGATE)
    back = []
    for row in rows:
        row = dict(row)
        labels = row.get('labels') or {}
        row['user'] = row_username(row)
        row['project'] = row_project(row)
        row['pod_type'] = labels.get('pod-type', '') or row.get('controller_kind', '')
        back.append(row)
    return back


def sum_rows(rows):
    """汇总行：pod 数 + 资源小时 + 费用（元，保留 2 位）。"""
    total = {
        'pod_count': len(rows),
        'cpu_core_hours': 0.0,
        'ram_gb_hours': 0.0,
        'gpu_hours': 0.0,
        'cpu_cost': 0.0,
        'ram_cost': 0.0,
        'gpu_cost': 0.0,
        'total_cost': 0.0,
    }
    for row in rows:
        total['cpu_core_hours'] += float(row.get('cpu_core_hours', 0) or 0)
        total['ram_gb_hours'] += float(row.get('ram_gb_hours', 0) or 0)
        total['gpu_hours'] += float(row.get('gpu_hours', 0) or 0)
        total['cpu_cost'] += float(row.get('cpu_cost', 0) or 0)
        total['ram_cost'] += float(row.get('ram_cost', 0) or 0)
        total['gpu_cost'] += float(row.get('gpu_cost', 0) or 0)
        total['total_cost'] += float(row.get('total_cost', 0) or 0)
    for key in ('cpu_core_hours', 'ram_gb_hours', 'gpu_hours'):
        total[key] = round(total[key], 4)
    for key in ('cpu_cost', 'ram_cost', 'gpu_cost', 'total_cost'):
        total[key] = round(total[key], 2)
    return total


def day_usage(date_str):
    """指定自然日的 pod 用量明细行（含 user/project 归属）。"""
    return pod_rows(day_window_rfc3339(date_str))


def usage_by_user(date_str):
    """按用户聚合指定自然日用量：{username: summary}。"""
    groups = {}
    for row in day_usage(date_str):
        groups.setdefault(row['user'], []).append(row)
    return {user: sum_rows(rows) for user, rows in groups.items()}


def usage_by_project(date_str):
    """按项目组聚合指定自然日用量：{project: summary}。"""
    groups = {}
    for row in day_usage(date_str):
        groups.setdefault(row['project'], []).append(row)
    return {project: sum_rows(rows) for project, rows in groups.items()}


def month_usage(username=None, project=None, now=None):
    """本自然月累计资源小时（cpu 核小时 / memory GiB 小时 / gpu 卡小时）：配额历史总和校验用。"""
    rows = pod_rows(month_window_rfc3339(now=now))
    if username:
        rows = [row for row in rows if row['user'] == username]
    if project:
        rows = [row for row in rows if row['project'] == project]
    summary = sum_rows(rows)
    return {'cpu': summary['cpu_core_hours'], 'memory': summary['ram_gb_hours'], 'gpu': summary['gpu_hours']}
