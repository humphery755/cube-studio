"""算力租赁实例生命周期：独立 Pod 创建/开机/关机/释放、泛域名入口 VirtualService、SSH 信息。

状态机：created → running ⇄ stopped → released；非法迁移显式拒绝。k8s 调用失败原样上抛。
"""
import datetime
import json
import secrets
import shlex
import string

from kubernetes.client.rest import ApiException
from sqlalchemy.orm import object_session

from myapp import app, db
from myapp.exceptions import MyappException
from myapp.models.model_rental_instance import RentalInstance
from myapp.utils import core
from myapp.utils.rental import cluster_k8s, require_enabled
from myapp.utils.rental import billing, market, storage

conf = app.config
TIME_FMT = '%Y-%m-%d %H:%M:%S'

RENTAL_TYPES = ('single_gpu', 'whole_machine')
CHARGE_MODES = ('on_demand', 'daily')
IMAGE_CATEGORIES = ('ide', 'dev', 'model_market', 'inference', 'custom')

STATUS_CREATED = 'created'
STATUS_RUNNING = 'running'
STATUS_STOPPED = 'stopped'
STATUS_RELEASED = 'released'
STATUSES = (STATUS_CREATED, STATUS_RUNNING, STATUS_STOPPED, STATUS_RELEASED)

TRANSITIONS = {
    STATUS_CREATED: {STATUS_RUNNING, STATUS_RELEASED},
    STATUS_RUNNING: {STATUS_STOPPED, STATUS_RELEASED},
    STATUS_STOPPED: {STATUS_RUNNING, STATUS_RELEASED},
    STATUS_RELEASED: set(),
}

DEFAULT_PORT = 8080
SSH_PORT_BASE = 30000
VS_GROUP = 'networking.istio.io'
VS_VERSION = 'v1alpha3'
VS_PLURAL = 'virtualservices'
_RUNTIME_MANAGED_FIELDS = {'id', 'created_on', 'changed_on', 'created_by_fk', 'changed_by_fk'}


def _fmt(moment):
    return moment.strftime(TIME_FMT)


def rental_namespace():
    return conf.get('RENTAL_NAMESPACE', 'rental')


def generate_ssh_password(length=12):
    alphabet = string.ascii_letters + string.digits
    return ''.join(secrets.choice(alphabet) for _ in range(length))


def _parse_image_config(value):
    if value in (None, ''):
        return {}
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value)
    except ValueError as e:
        raise MyappException('image_config 不是合法 JSON：%s' % e)
    if not isinstance(parsed, dict):
        raise MyappException('image_config 必须是 JSON 对象')
    return parsed


def _cluster_host(cluster_name):
    cluster = (conf.get('CLUSTERS', {}) or {}).get(cluster_name) or {}
    return cluster.get('HOST', '') or ''


def _session(instance, session=None):
    return session or object_session(instance) or db.session


def apply_instance_defaults(item, user):
    """FAB add / create_instance 共用：字段校验 + 单价计算 + SSH/命名空间/集群默认值。"""
    require_enabled()
    if user is None:
        raise MyappException('租赁实例必须指定归属用户')
    if item.rental_type not in RENTAL_TYPES:
        raise MyappException('租赁类型非法：%s（可选 %s）' % (item.rental_type, '/'.join(RENTAL_TYPES)))
    if item.charge_mode not in CHARGE_MODES:
        raise MyappException('计费方式非法：%s（可选 %s）' % (item.charge_mode, '/'.join(CHARGE_MODES)))
    if item.image_category not in IMAGE_CATEGORIES:
        raise MyappException('镜像类目非法：%s（可选 %s）' % (item.image_category, '/'.join(IMAGE_CATEGORIES)))
    image_config = _parse_image_config(item.image_config)
    if not image_config.get('image'):
        raise MyappException('image_config 缺少 image')
    expand = item.expand_dict if item.expand else {}
    cluster = expand.get('cluster') or conf.get('ENVIRONMENT') or ''
    if cluster not in (conf.get('CLUSTERS', {}) or {}):
        raise MyappException('集群 %s 不存在' % cluster)
    item.resource_cpu = str(item.resource_cpu or '1')
    item.resource_memory = str(item.resource_memory or '1G')
    item.resource_gpu = str(item.resource_gpu if item.resource_gpu not in (None, '') else '0')
    if item.price_per_hour is None or float(item.price_per_hour) <= 0:
        gpu_num, gpu_type, _ = core.get_gpu(item.resource_gpu)
        if gpu_num > 0:
            unit_price = market.price_for_gpu_type(gpu_type)
            if unit_price is None:
                raise MyappException('RENTAL_PRICES 未配置卡型 %s 的每小时单价' % gpu_type)
            item.price_per_hour = round(gpu_num * unit_price, 4)
        else:
            item.price_per_hour = 0.0
    else:
        item.price_per_hour = float(item.price_per_hour)
    item.price_text = item.price_text or ('%s 元/小时' % item.price_per_hour)
    item.image_config = json.dumps(image_config, ensure_ascii=False)
    item.status = STATUS_CREATED
    item.namespace = item.namespace or rental_namespace()
    item.pod_name = item.pod_name or ''
    item.storage_lease_id = item.storage_lease_id or ''
    item.ssh_user = item.ssh_user or 'root'
    item.ssh_password = item.ssh_password or generate_ssh_password()
    host = _cluster_host(cluster)
    item.host = item.host or host
    item.ssh_host = item.ssh_host or host
    item.url = item.url or ''
    expand['cluster'] = cluster
    expand.setdefault('used_seconds', 0)
    item.expand = json.dumps(expand, ensure_ascii=False)
    item.created_by_fk = user.id
    return item


def assign_ssh_port(instance):
    if not instance.ssh_port:
        instance.ssh_port = SSH_PORT_BASE + int(instance.id)
    return instance.ssh_port


def create_instance(session, user, data, now=None):
    columns = {column.name for column in RentalInstance.__table__.columns} - _RUNTIME_MANAGED_FIELDS
    unknown = set(data) - columns
    if unknown:
        raise MyappException('未知字段：%s' % ','.join(sorted(unknown)))
    item = RentalInstance(**{key: value for key, value in data.items() if key in columns})
    apply_instance_defaults(item, user)
    session.add(item)
    session.flush()
    assign_ssh_port(item)
    session.commit()
    return item


def _assert_transition(instance, target):
    allowed = TRANSITIONS.get(instance.status)
    if allowed is None:
        raise MyappException('实例状态非法：%s' % instance.status)
    if target not in allowed:
        raise MyappException('实例状态 %s 不允许迁移到 %s' % (instance.status, target))


def build_entry_url(host, name):
    host_name = (host or '').split('|')[-1].strip()
    if not host_name:
        return '/rental/%s/' % name
    return 'http://%s/rental/%s/' % (host_name, name)


def apply_entry(k8s_client, namespace, name, host, port):
    """泛域名入口：VirtualService 把 /rental/<name>/ 转发到实例 Service。"""
    host_name = (host or '').split('|')[-1].strip().split(':')[0].strip()
    entry_host = '*' if (not host_name or core.checkip(host_name)) else host_name
    body = {
        'apiVersion': 'networking.istio.io/v1alpha3',
        'kind': 'VirtualService',
        'metadata': {'name': name, 'namespace': namespace},
        'spec': {
            'gateways': ['kubeflow/kubeflow-gateway'],
            'hosts': [entry_host],
            'http': [{
                'match': [{'uri': {'prefix': '/rental/%s/' % name}}],
                'rewrite': {'uri': '/'},
                'route': [{
                    'destination': {
                        'host': '%s.%s.svc.cluster.local' % (name, namespace),
                        'port': {'number': int(port)},
                    }
                }],
                'timeout': '3000s',
            }],
        },
    }
    try:
        k8s_client.CustomObjectsApi.create_namespaced_custom_object(
            group=VS_GROUP, version=VS_VERSION, namespace=namespace,
            plural=VS_PLURAL, body=body)
    except ApiException as e:
        if e.status != 409:
            raise


def delete_entry(k8s_client, namespace, name):
    try:
        k8s_client.CustomObjectsApi.delete_namespaced_custom_object(
            group=VS_GROUP, version=VS_VERSION, namespace=namespace,
            plural=VS_PLURAL, name=name)
    except ApiException as e:
        if e.status != 404:
            raise
    try:
        k8s_client.v1.delete_namespaced_service(name=name, namespace=namespace)
    except ApiException as e:
        if e.status != 404:
            raise


def _delete_pod(k8s_client, namespace, name):
    try:
        k8s_client.v1.delete_namespaced_pod(name, namespace, grace_period_seconds=0)
    except ApiException as e:
        if e.status != 404:
            raise


def _delete_runtime(instance, k8s_client):
    expand = instance.expand_dict
    if expand.get('runtime') != 'active':
        return
    k8s = k8s_client or cluster_k8s(instance.cluster_name)
    namespace = instance.namespace or rental_namespace()
    name = instance.pod_name or 'rental-%s' % instance.id
    _delete_pod(k8s, namespace, name)
    delete_entry(k8s, namespace, name)
    expand['runtime'] = 'deleted'
    instance.expand = json.dumps(expand, ensure_ascii=False)


def _accrue_used_seconds(instance, now):
    expand = instance.expand_dict
    if instance.status == STATUS_RUNNING and instance.start_time:
        start = datetime.datetime.strptime(instance.start_time, TIME_FMT)
        expand['used_seconds'] = float(expand.get('used_seconds', 0) or 0) + max(
            0.0, (now - start).total_seconds())
    instance.expand = json.dumps(expand, ensure_ascii=False)


def start_instance(instance, user=None, k8s_client=None, now=None, session=None):
    """开机：创建独立 Pod + Service + 泛域名 VirtualService，挂载用户 workspace PVC。"""
    require_enabled()
    _assert_transition(instance, STATUS_RUNNING)
    session = _session(instance, session)
    now = now or datetime.datetime.now()
    owner = user or instance.created_by
    if owner is None:
        raise MyappException('租赁实例缺少归属用户')
    cluster = instance.cluster_name or conf.get('ENVIRONMENT') or ''
    k8s = k8s_client or cluster_k8s(cluster)
    image_config = instance.image_config_dict
    if not image_config.get('image'):
        raise MyappException('image_config 缺少 image')
    namespace = instance.namespace or rental_namespace()
    name = instance.pod_name or 'rental-%s' % instance.id
    workspace = storage.ensure_workspace(session, owner, cluster, k8s_client=k8s, now=now)
    ports = [int(port) for port in (image_config.get('ports') or [DEFAULT_PORT])]
    command = image_config.get('command')
    if isinstance(command, str):
        command = shlex.split(command)
    labels = {'app': name, 'user': owner.username, 'pod-type': 'rental', 'rental-id': str(instance.id)}
    pod, _spec = k8s.make_pod(
        namespace=namespace,
        name=name,
        labels=labels,
        annotations={'rental-id': str(instance.id)},
        command=command,
        args=image_config.get('args'),
        volume_mount='%s(pvc-share):%s' % (workspace.pvc_name, workspace.mount_path),
        working_dir=image_config.get('working_dir') or workspace.mount_path,
        node_selector=image_config.get('node_selector') or '',
        resource_memory='0G~' + str(instance.resource_memory),
        resource_cpu='0~' + str(instance.resource_cpu),
        resource_gpu=str(instance.resource_gpu),
        image_pull_policy=conf.get('IMAGE_PULL_POLICY', 'Always'),
        image_pull_secrets=conf.get('HUBSECRET', []),
        image=image_config['image'],
        hostAliases=conf.get('HOSTALIASES', ''),
        env=image_config.get('env') or {},
        privileged=image_config.get('privileged'),
        accounts=conf.get('JUPYTER_ACCOUNTS', ''),
        username=owner.username,
        ports=ports,
        restart_policy='Never',
        node_name=image_config.get('node_name') or '',
    )
    k8s.v1.create_namespaced_pod(namespace, pod)
    k8s.create_service(namespace=namespace, name=name, username=owner.username,
                       ports=[ports[0]], selector=labels)
    host = _cluster_host(cluster)
    apply_entry(k8s, namespace, name, host, ports[0])
    instance.pod_name = name
    instance.namespace = namespace
    instance.host = host
    instance.url = build_entry_url(host, name)
    instance.ssh_host = instance.ssh_host or host
    assign_ssh_port(instance)
    instance.start_time = _fmt(now)
    instance.stop_time = ''
    instance.status = STATUS_RUNNING
    expand = instance.expand_dict
    expand['runtime'] = 'active'
    instance.expand = json.dumps(expand, ensure_ascii=False)
    session.commit()
    return instance


def stop_instance(instance, k8s_client=None, now=None, session=None):
    """关机：删除 Pod/Service/VirtualService 并累计使用时长。"""
    require_enabled()
    _assert_transition(instance, STATUS_STOPPED)
    session = _session(instance, session)
    now = now or datetime.datetime.now()
    _delete_runtime(instance, k8s_client)
    _accrue_used_seconds(instance, now)
    instance.status = STATUS_STOPPED
    instance.stop_time = _fmt(now)
    session.commit()
    return instance


def release_instance(instance, k8s_client=None, now=None, session=None, settle=True):
    """释放：清理运行资源、结算费用（余额不足标欠费）、置 released（不可再开机）。"""
    require_enabled()
    _assert_transition(instance, STATUS_RELEASED)
    session = _session(instance, session)
    now = now or datetime.datetime.now()
    if instance.status == STATUS_RUNNING:
        _delete_runtime(instance, k8s_client)
        _accrue_used_seconds(instance, now)
    instance.status = STATUS_RELEASED
    instance.release_time = _fmt(now)
    if settle:
        billing.charge_instance(instance, now=now, session=session)
    session.commit()
    return instance


def get_ssh_info(instance):
    if instance.status != STATUS_RUNNING:
        raise MyappException('实例未运行，无 SSH 登录信息')
    return {
        'ssh_host': instance.ssh_host,
        'ssh_port': instance.ssh_port,
        'ssh_user': instance.ssh_user,
        'ssh_password': instance.ssh_password,
        'command': 'ssh -p %s %s@%s' % (instance.ssh_port, instance.ssh_user, instance.ssh_host),
    }
