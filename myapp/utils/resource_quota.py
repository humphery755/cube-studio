"""并行任务资源配额（04-管理.md G2-3）。

提交任务时聚合该用户/项目组在跑任务（k8s pod 归属）的 CPU/内存/GPU 求和校验，
超限显式拒绝（报错含当前用量与申请值与上限）。配额值 = config 全局默认
（MAX_PARALLEL_TASK_CPU/MEM/GPU，0=不限制）+ 项目组 expand.max_parallel_resources 覆盖。
历史任务总和（本自然月资源小时，配额行 max_history_*，经 OpenCost 统计）由
get_history_limits + billing.quota_scenes 消费；审批放行钩子留接口（G3-3 ENABLE_TASK_APPROVE 接入）。
"""
import json

from myapp import conf
from myapp.exceptions import MyappException
from myapp.utils.py.py_k8s import K8s

_QUOTA_KEYS = ('cpu', 'memory', 'gpu')


def parse_request_resources(resource_cpu, resource_memory, resource_gpu):
    """把任务表单的 cpu/内存/gpu 拆成请求量数值（cpu 取 min 段、去卡型后缀）。"""
    def to_cpu(value):
        value = (value or '0').split('(')[0].split('~')[0].strip() or '0'
        return float(value or '0')

    def to_memory(value):
        value = (value or '0G').upper()
        value = value.split('~')[0].strip() or '0'
        if value.endswith('G'):
            return float(value[:-1] or '0')
        if value.endswith('M'):
            return float(value[:-1] or '0') / 1024
        return float(value or '0')

    def to_gpu(value):
        value = (value or '0').split('(')[0].strip() or '0'
        return float(value or '0')

    return {
        "cpu": to_cpu(resource_cpu),
        "memory": to_memory(resource_memory),
        "gpu": to_gpu(resource_gpu),
    }


def _quota_namespaces():
    """参与并行配额核算的命名空间（pipeline/jupyter/service/automl）。"""
    return list({
        conf.get('PIPELINE_NAMESPACE', 'pipeline'),
        conf.get('NOTEBOOK_NAMESPACE', 'jupyter'),
        conf.get('SERVICE_NAMESPACE', 'service'),
        conf.get('AUTOML_NAMESPACE', 'automl'),
    })


def _user_id(user):
    """user 可为 MyUser 或用户名字符串；返回用户 id（未知返回 None）。"""
    if user is None:
        return None
    uid = getattr(user, 'id', None)
    if isinstance(uid, int):
        return uid
    from myapp import db
    from myapp.security import MyUser
    return db.session.query(MyUser.id).filter_by(username=str(user)).scalar()


def _quota_row(project=None, user=None):
    """R6 配额行解析：用户配额（项目+用户）> 项目组配额（项目行）> 用户级配额（无项目）> None。"""
    from myapp import db
    from myapp.models.model_quota import Quota
    project_id = getattr(project, 'id', None)
    project_id = project_id if isinstance(project_id, int) else None
    user_id = _user_id(user)
    if project_id is None and user_id is None:
        return None
    if project_id is not None and user_id is not None:
        row = db.session.query(Quota).filter_by(project_id=project_id, user_id=user_id).first()
        if row:
            return row
    if project_id is not None:
        row = db.session.query(Quota).filter_by(project_id=project_id, user_id=None).first()
        if row:
            return row
    if user_id is not None:
        return db.session.query(Quota).filter_by(project_id=None, user_id=user_id).first()
    return None


def get_quota_limits(project=None, user=None):
    """并行任务总和上限：配额行（用户 > 项目组）> 项目组 expand 覆盖 > 全局默认（0=不限）。"""
    row = _quota_row(project, user)
    if row is not None:
        return {
            "cpu": int(row.max_parallel_cpu or 0),
            "memory": int(row.max_parallel_mem or 0),
            "gpu": int(row.max_parallel_gpu or 0),
        }
    limits = {
        "cpu": int(conf.get('MAX_PARALLEL_TASK_CPU', 0) or 0),
        "memory": int(conf.get('MAX_PARALLEL_TASK_MEM', 0) or 0),
        "gpu": int(conf.get('MAX_PARALLEL_TASK_GPU', 0) or 0),
    }
    if project and project.expand:
        try:
            expand = json.loads(project.expand) if isinstance(project.expand, str) else project.expand
        except (ValueError, TypeError):
            return limits
        override = (expand or {}).get('max_parallel_resources', {}) or {}
        for key in _QUOTA_KEYS:
            if key in override and str(override[key]).strip() != '':
                limits[key] = int(override[key])
    return limits


def get_task_limits(project=None, user=None):
    """单任务上限：配额行 max_task_* > config MAX_TASK_*（0=不限）。"""
    row = _quota_row(project, user)
    if row is not None:
        return {
            "cpu": int(row.max_task_cpu or 0),
            "memory": int(row.max_task_mem or 0),
            "gpu": int(row.max_task_gpu or 0),
        }
    return {
        "cpu": int(conf.get('MAX_TASK_CPU', 0) or 0),
        "memory": int(conf.get('MAX_TASK_MEM', 0) or 0),
        "gpu": int(conf.get('MAX_TASK_GPU', 0) or 0),
    }


def get_history_limits(project=None, user=None):
    """历史任务总和上限（本自然月资源小时）：配额行 max_history_* > config MAX_HISTORY_TASK_*（0=不限）。"""
    row = _quota_row(project, user)
    if row is not None:
        return {
            "cpu": int(getattr(row, 'max_history_cpu', 0) or 0),
            "memory": int(getattr(row, 'max_history_mem', 0) or 0),
            "gpu": int(getattr(row, 'max_history_gpu', 0) or 0),
        }
    return {
        "cpu": int(conf.get('MAX_HISTORY_TASK_CPU', 0) or 0),
        "memory": int(conf.get('MAX_HISTORY_TASK_MEM', 0) or 0),
        "gpu": int(conf.get('MAX_HISTORY_TASK_GPU', 0) or 0),
    }


def enforce_task_limits(project, user, resource_cpu='0', resource_memory='0', resource_gpu='0'):
    """单任务上限校验（仅显式配额行生效）：超限显式拒绝；无配额行=沿用既有 check_resource_* 自动收敛。"""
    row = _quota_row(project, user)
    if row is None:
        return
    requested = parse_request_resources(resource_cpu, resource_memory, resource_gpu)
    limits = {
        "cpu": int(row.max_task_cpu or 0),
        "memory": int(row.max_task_mem or 0),
        "gpu": int(row.max_task_gpu or 0),
    }
    for key in _QUOTA_KEYS:
        limit = limits.get(key, 0)
        if limit > 0 and requested.get(key, 0) > limit:
            raise MyappException(
                '单任务%s资源超限：本次申请 %s，配额上限 %s' % (key, requested.get(key, 0), limit))


def _pod_belongs(pod, username, org):
    """该 pod 是否归属核算维度：用户维度看 username，项目组维度看 org。"""
    if username:
        return pod.get('username', '') == username
    if org:
        return pod.get('node_selector', {}).get('org', '') == org
    return True


def _sum_pods(k8s_client, namespaces, username=None, org=None):
    total = {"cpu": 0, "memory": 0, "gpu": 0}
    for ns in namespaces:
        for pod in k8s_client.get_pods(namespace=ns, cache=True) or []:
            if not k8s_client.exist_hold_resource(pod):
                continue
            if not _pod_belongs(pod, username, org):
                continue
            total["cpu"] += float(pod.get('cpu', 0) or 0)
            total["memory"] += float(pod.get('memory', 0) or 0)
            total["gpu"] += float(pod.get('gpu', 0) or 0)
    return {k: round(v, 2) for k, v in total.items()}


def sum_running_resources(username=None, org=None, project=None):
    """聚合在跑 pod 资源占用；集群不可达属于系统错误，上抛不静默按 0 用量放行。"""
    kubeconfig = ''
    if project and project.cluster:
        kubeconfig = project.cluster.get('KUBECONFIG', '') if hasattr(project.cluster, 'get') else ''
    k8s_client = K8s(kubeconfig)
    # 可达性探针：核算不了配额就不放行新任务（规则 8/11，禁静默降级）
    k8s_client.get_node(raise_on_error=True)
    dimension = conf.get('PARALLEL_TASK_QUOTA_BY', 'user')
    if dimension == 'project':
        return _sum_pods(k8s_client, _quota_namespaces(), username=None, org=org or username)
    return _sum_pods(k8s_client, _quota_namespaces(), username=username, org=None)


def check_parallel_quota(username, org=None, resource_cpu='0', resource_memory='0',
                         resource_gpu='0', project=None, approve_hook=None, user=None):
    """提交任务前的并行配额校验；超限 raise MyappException（含用量/申请/上限）。

    approve_hook(dimension, usage, requested, limits) -> bool：G3-3 审批放行钩子，
    返回 True 放行，False/缺省=拒绝。
    """
    limits = get_quota_limits(project, user=user or username)
    if not any(limits.values()):
        # 全部维度不限制：跳过无谓的 k8s 核算
        return
    requested = parse_request_resources(resource_cpu, resource_memory, resource_gpu)
    dimension = conf.get('PARALLEL_TASK_QUOTA_BY', 'user')
    usage = sum_running_resources(username=username if dimension == 'user' else None,
                                  org=org if dimension == 'project' else None,
                                  project=project)

    for key in _QUOTA_KEYS:
        limit = limits.get(key, 0)
        if limit <= 0:
            continue
        new_total = usage.get(key, 0) + requested.get(key, 0)
        if new_total > limit:
            # 审批放行钩子（G3-3 ENABLE_TASK_APPROVE 接入点）：True=放行，False/None=拒绝
            if approve_hook:
                pending = {'usage': usage, 'requested': requested, 'limits': limits,
                           'dimension': dimension, 'username': username, 'org': org,
                           'resource_type': key}
                if approve_hook(pending):
                    return
            raise MyappException(
                '并行%s资源超限：当前已用 %s，本次申请 %s，上限 %s（合计 %s 超限）'
                % (key, usage.get(key, 0), requested.get(key, 0), limit, new_total)
            )