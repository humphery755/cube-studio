"""6 场景配额校验（平台胶水）：notebook / docker / pipeline / nni / service / inference。

复用 resource_quota 的单任务上限与并行任务总和校验；历史任务总和经 OpenCost 查询本自然月
资源小时（metering.month_usage），超过配额行 max_history_* 显式拒绝。
"""
from myapp.exceptions import MyappException
from myapp.utils import resource_quota
from myapp.utils.billing import metering

SCENES = ('notebook', 'docker', 'pipeline', 'nni', 'service', 'inference')


def check_scene_quota(scene, user, project, resource_cpu='0', resource_memory='0', resource_gpu='0', approve_hook=None):
    """场景提交前配额校验：单任务上限 + 并行任务总和 + 历史任务总和；超限 raise MyappException。"""
    if scene not in SCENES:
        raise MyappException('未知配额场景：%s（可选 %s）' % (scene, '/'.join(SCENES)))
    username = getattr(user, 'username', None) or (user if isinstance(user, str) else '')
    org = getattr(project, 'org', None) if project is not None else None
    resource_quota.enforce_task_limits(project, user, resource_cpu, resource_memory, resource_gpu)
    resource_quota.check_parallel_quota(
        username=username or '', org=org,
        resource_cpu=resource_cpu, resource_memory=resource_memory, resource_gpu=resource_gpu,
        project=project, user=user, approve_hook=approve_hook)
    limits = resource_quota.get_history_limits(project, user)
    if not any(limits.values()):
        return
    usage = metering.month_usage(username=username or None,
                                 project=getattr(project, 'name', None) if not username else None)
    for key in ('cpu', 'memory', 'gpu'):
        limit = int(limits.get(key, 0) or 0)
        if limit <= 0:
            continue
        used = usage.get(key, 0)
        if used > limit:
            raise MyappException(
                '历史%s资源超限：本自然月已用 %s 资源小时，配额上限 %s 资源小时' % (key, used, limit))
