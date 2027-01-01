"""任务流（L49-7）补缺：Workflow 暂停/恢复（Argo Workflow CRD spec.suspend）与
定时调度最大保留实例数 expired_limit 的检查/清理纯函数。

- 暂停/恢复直接 patch Argo 官方 Workflow CRD 的 `spec.suspend`（不进自造状态机）；
- expired_limit 语义与既有 `myapp/tasks/schedules.py:upload_timerun` 一致：保留 execution_date
  最新的 N 个定时实例（N=0 表示不限制），其余实例删除；
- 集群操作错误显式上抛（404 → 业务「不存在」ValueError，其余系统错误原样抛出）。
"""
import datetime

from flask_babel import gettext as __

WORKFLOW_GROUP = 'argoproj.io'
WORKFLOW_VERSION = 'v1alpha1'
WORKFLOW_PLURAL = 'workflows'
TERMINAL_STATES = {'Succeeded', 'Failed', 'Error', 'Deleted'}


def _api_exception():
    from kubernetes.client.rest import ApiException
    return ApiException


def build_suspend_patch(suspend):
    """Argo Workflow 暂停/恢复 patch body：spec.suspend 布尔值。"""
    return {'spec': {'suspend': bool(suspend)}}


def _get_workflow(k8s_client, namespace, name):
    ApiException = _api_exception()
    try:
        return k8s_client.CustomObjectsApi.get_namespaced_custom_object(
            group=WORKFLOW_GROUP, version=WORKFLOW_VERSION, namespace=namespace,
            plural=WORKFLOW_PLURAL, name=name)
    except ApiException as e:
        if e.status == 404:
            raise ValueError(__('workflow 不存在：%s/%s') % (namespace, name))
        raise


def set_workflow_suspend(k8s_client, namespace, name, suspend):
    """patch Argo Workflow CRD `spec.suspend`，返回 {name, namespace, suspended}。"""
    if not namespace or not name:
        raise ValueError(__('暂停/恢复 workflow 缺少 namespace 或 name'))
    k8s_client.CustomObjectsApi.patch_namespaced_custom_object(
        group=WORKFLOW_GROUP, version=WORKFLOW_VERSION, namespace=namespace,
        plural=WORKFLOW_PLURAL, name=name, body=build_suspend_patch(suspend))
    return {'name': name, 'namespace': namespace, 'suspended': bool(suspend)}


def pause_workflow(k8s_client, namespace, name):
    """暂停运行中的 workflow；已结束状态显式拒绝（业务校验），已暂停则幂等返回。"""
    crd = _get_workflow(k8s_client, namespace, name)
    phase = (crd.get('status') or {}).get('phase', '')
    if phase in TERMINAL_STATES:
        raise ValueError(__('workflow %s 已结束（%s），无法暂停') % (name, phase))
    result = set_workflow_suspend(k8s_client, namespace, name, True)
    result['already_suspended'] = phase == 'Suspended'
    return result


def resume_workflow(k8s_client, namespace, name):
    """恢复处于 Suspended 的 workflow；已结束状态显式拒绝。"""
    crd = _get_workflow(k8s_client, namespace, name)
    phase = (crd.get('status') or {}).get('phase', '')
    if phase in TERMINAL_STATES:
        raise ValueError(__('workflow %s 已结束（%s），无法恢复') % (name, phase))
    result = set_workflow_suspend(k8s_client, namespace, name, False)
    result['was_suspended'] = phase == 'Suspended'
    return result


def _field(item, name):
    if isinstance(item, dict):
        return item.get(name)
    return getattr(item, name, None)


def _ordered_timeruns(timeruns):
    return sorted(timeruns or [], key=lambda item: str(_field(item, 'execution_date') or ''), reverse=True)


def latest_run_ids(timeruns, expired_limit):
    """按 execution_date 倒序取最新 expired_limit 个定时实例的 run_id；0/空表示不限制（返回 []）。"""
    limit = int(expired_limit or 0)
    if limit <= 0:
        return []
    ordered = _ordered_timeruns(timeruns)
    ids = []
    for item in ordered[:limit]:
        run_id = _field(item, 'run_id')
        if run_id:
            ids.append(run_id)
    return ids


def select_expired_run_ids(timeruns, expired_limit):
    """返回超出保留数、需要清理的旧定时实例 run_id（保持时间倒序）。"""
    limit = int(expired_limit or 0)
    if limit <= 0:
        return []
    ordered = _ordered_timeruns(timeruns)
    expired = []
    for item in ordered[limit:]:
        run_id = _field(item, 'run_id')
        if run_id and run_id not in expired:
            expired.append(run_id)
    return expired


def cleanup_expired_workflows(k8s_client, crd_info, namespace, run_ids):
    """对过期 run_id 逐个删除集群 workflow（调用 K8s.delete_workflow，系统错误上抛）。"""
    deleted = []
    for run_id in run_ids or []:
        k8s_client.delete_workflow(all_crd_info=crd_info, namespace=namespace, run_id=run_id)
        deleted.append(run_id)
    return deleted


def validate_backfill_time(value):
    """校验补录起点 cronjob_start_time 格式（空串合法，表示未设置补录）。"""
    if value is None or str(value).strip() == '':
        return ''
    text = str(value).strip()
    try:
        datetime.datetime.strptime(text, '%Y-%m-%d %H:%M:%S')
    except ValueError as e:
        raise ValueError(__('补录起点时间格式非法（应为 YYYY-MM-DD HH:MM:SS）：%r') % value) from e
    return text
