"""存储租赁：PVC storagelease-{id}、workspace 惰性创建/仅可扩容、释放删数据、事件分段账单。"""
import datetime
import json

from kubernetes.client.rest import ApiException

from myapp import app, db
from myapp.exceptions import MyappException
from myapp.models.model_bill import Bill
from myapp.models.model_storage_lease import StorageLease
from myapp.utils.rental import cluster_k8s, require_enabled

conf = app.config
TIME_FMT = '%Y-%m-%d %H:%M:%S'
STATUS_ACTIVE = 'active'
STATUS_RELEASED = 'released'
DEFAULT_HOST_PATH = '/data/k8s/kubeflow'


def _fmt(moment):
    return moment.strftime(TIME_FMT)


def workspace_free_gb():
    return float(conf.get('RENTAL_WORKSPACE_FREE_GB', 20))


def datadisk_price_per_gb_hour():
    return float(conf.get('RENTAL_DATADISK_PRICE_PER_GB_HOUR', 0))


def storage_max_gb():
    return float(conf.get('RENTAL_STORAGE_MAX', 10000))


def storage_namespace():
    return conf.get('RENTAL_NAMESPACE', 'rental')


def pvc_name_for(lease_id):
    return 'storagelease-%s' % lease_id


def _size_gi(size):
    size = float(size)
    if size.is_integer():
        return '%dGi' % int(size)
    return '%sGi' % size


def free_quota_gb(lease):
    return workspace_free_gb() if lease.is_workspace else 0.0


def chargeable_gb(lease):
    return max(0.0, float(lease.size or 0) - free_quota_gb(lease))


def bill_amount(size, is_workspace, hours):
    """金额 = max(0, size − 免费额度) × RENTAL_DATADISK_PRICE_PER_GB_HOUR × 小时数。"""
    quota = workspace_free_gb() if is_workspace else 0.0
    chargeable = max(0.0, float(size or 0) - quota)
    return round(chargeable * datadisk_price_per_gb_hour() * float(hours), 2)


def get_workspace(session, user_id, cluster):
    return session.query(StorageLease).filter_by(
        user_id=user_id, cluster=cluster, is_workspace=True).first()


def segment_start(lease, fallback=None):
    bill_start = lease.expand_dict.get('bill_start')
    if bill_start:
        return datetime.datetime.strptime(bill_start, TIME_FMT)
    return lease.created_on or fallback or datetime.datetime.now()


def create_bill_segment(session, lease, end_time):
    """结算当前计费段（start → end_time）：金额 > 0 才落 Bill，bill_id = 盘 id + 段起点唯一。"""
    start = segment_start(lease, fallback=end_time)
    hours = max(0.0, (end_time - start).total_seconds() / 3600.0)
    amount = bill_amount(lease.size, lease.is_workspace, hours)
    if amount <= 0:
        return None
    bill_id = 'storagelease_%s_%s' % (lease.id, start.strftime('%Y%m%d%H%M%S'))
    existing = session.query(Bill).filter(Bill.bill_id == bill_id).first()
    if existing is not None:
        return existing
    bill = Bill(
        user_id=lease.user_id,
        bill_id=bill_id,
        status='unpaid',
        date=_fmt(end_time),
        amount=str(amount),
        discount_amount='0',
        voucher='0',
        balance_payment='0',
        details='存储租赁 %s %sG %.2f 小时' % (lease.name, lease.size, hours),
        expand=json.dumps({
            'bill_type': 'storage_lease',
            'storage_lease_id': lease.id,
            'start': _fmt(start),
            'end': _fmt(end_time),
            'size': lease.size,
            'chargeable_gb': chargeable_gb(lease),
            'hours': round(hours, 4),
            'price_per_gb_hour': datadisk_price_per_gb_hour(),
        }, ensure_ascii=False),
    )
    session.add(bill)
    session.flush()
    return bill


def detect_storage_class(k8s_client):
    """读集群默认 StorageClass；未配置返回 ''（走 hostpath 名义容量）。"""
    api = getattr(k8s_client, 'StorageV1Api', None)
    if api is None:
        from kubernetes import client
        api = client.StorageV1Api(k8s_client.v1.api_client)
    for storage_class in api.list_storage_class().items or []:
        annotations = (storage_class.metadata.annotations or {}) if storage_class.metadata else {}
        if (annotations.get('storageclass.kubernetes.io/is-default-class') == 'true'
                or annotations.get('storageclass.beta.kubernetes.io/is-default-class') == 'true'):
            return storage_class.metadata.name
    return ''


def _create_or_exists(func, **kwargs):
    """创建 k8s 对象；409 已存在视为幂等成功，其他错误显式上抛。"""
    try:
        func(**kwargs)
    except ApiException as e:
        if e.status != 409:
            raise


def _delete_or_missing(func, **kwargs):
    """删除 k8s 对象；404 视为已删除，其他错误显式上抛。"""
    try:
        func(**kwargs)
    except ApiException as e:
        if e.status != 404:
            raise


def apply_pvc(lease, k8s_client, size):
    """按是否配置 StorageClass 创建 PVC：有则真实限额，无则 hostpath 名义容量。"""
    namespace = storage_namespace()
    name = lease.pvc_name or pvc_name_for(lease.id)
    storage_class = detect_storage_class(k8s_client)
    expand = lease.expand_dict
    if storage_class:
        pvc_body = {
            'apiVersion': 'v1',
            'kind': 'PersistentVolumeClaim',
            'metadata': {'name': name, 'namespace': namespace,
                         'labels': {'app': 'storagelease', 'lease-id': str(lease.id)}},
            'spec': {
                'accessModes': ['ReadWriteMany'],
                'resources': {'requests': {'storage': _size_gi(size)}},
                'storageClassName': storage_class,
            },
        }
        expand['backend'] = 'storageclass'
        expand['storage_class'] = storage_class
        _create_or_exists(k8s_client.v1.create_namespaced_persistent_volume_claim,
                          namespace=namespace, body=pvc_body)
    else:
        host_root = (conf.get('WORKSPACE_HOST_PATH') or DEFAULT_HOST_PATH).rstrip('/')
        pv_name = '%s-pv' % name
        pv_body = {
            'apiVersion': 'v1',
            'kind': 'PersistentVolume',
            'metadata': {'name': pv_name,
                         'labels': {'app': 'storagelease', 'lease-id': str(lease.id)}},
            'spec': {
                'capacity': {'storage': _size_gi(size)},
                'accessModes': ['ReadWriteMany'],
                'hostPath': {'path': '%s/storagelease/%s' % (host_root, name)},
                'persistentVolumeReclaimPolicy': 'Retain',
                'storageClassName': '',
            },
        }
        pvc_body = {
            'apiVersion': 'v1',
            'kind': 'PersistentVolumeClaim',
            'metadata': {'name': name, 'namespace': namespace,
                         'labels': {'app': 'storagelease', 'lease-id': str(lease.id)}},
            'spec': {
                'accessModes': ['ReadWriteMany'],
                'resources': {'requests': {'storage': _size_gi(size)}},
                'storageClassName': '',
                'volumeName': pv_name,
            },
        }
        expand['backend'] = 'hostpath'
        expand['storage_class'] = ''
        _create_or_exists(k8s_client.v1.create_persistent_volume, body=pv_body)
        _create_or_exists(k8s_client.v1.create_namespaced_persistent_volume_claim,
                          namespace=namespace, body=pvc_body)
    lease.expand = json.dumps(expand, ensure_ascii=False)
    return storage_class


def prepare_new_lease(item, user, session, now=None):
    """落库前校验与默认值：仅开放用户 workspace（普通共享盘 v1 预留不开放）。"""
    require_enabled()
    if user is None:
        raise MyappException('存储盘必须指定归属用户')
    if not item.is_workspace:
        raise MyappException('普通共享盘 v1 暂不开放，当前仅支持用户 workspace')
    clusters = conf.get('CLUSTERS', {}) or {}
    cluster = item.cluster or conf.get('ENVIRONMENT') or ''
    if cluster not in clusters:
        raise MyappException('集群 %s 不存在' % cluster)
    if get_workspace(session, user.id, cluster) is not None:
        raise MyappException('该集群已存在 workspace，请使用扩容端点')
    free_gb = workspace_free_gb()
    max_gb = storage_max_gb()
    size = float(item.size) if item.size not in (None, '', 0) else free_gb
    if size < free_gb:
        raise MyappException('workspace 容量不能小于免费额度 %sG' % free_gb)
    if size > max_gb:
        raise MyappException('容量超过上限 %sG' % max_gb)
    now = now or datetime.datetime.now()
    item.user_id = user.id
    item.cluster = cluster
    item.is_workspace = True
    item.name = item.name or '%s-workspace' % user.username
    item.size = size
    item.mount_path = item.mount_path or '/mnt/%s' % user.username
    item.status = STATUS_ACTIVE
    item.expand = json.dumps({'bill_start': _fmt(now), 'backend': '',
                              'storage_class': ''}, ensure_ascii=False)
    item.created_by_fk = user.id
    return item


def create_lease(session, user, name, cluster, size=None, is_workspace=True,
                 k8s_client=None, now=None):
    lease = StorageLease(name=name, cluster=cluster, size=size if size is not None else 0,
                         is_workspace=is_workspace)
    prepare_new_lease(lease, user, session, now=now)
    session.add(lease)
    session.flush()
    lease.pvc_name = pvc_name_for(lease.id)
    try:
        apply_pvc(lease, k8s_client or cluster_k8s(cluster), lease.size)
    except Exception:
        session.rollback()
        raise
    session.commit()
    return lease


def finalize_new_lease(session, lease, k8s_client=None):
    """FAB add 落库后置 pvc_name 并创建 PVC；失败回滚删除该行并上抛。"""
    try:
        session.flush()
        lease.pvc_name = pvc_name_for(lease.id)
        apply_pvc(lease, k8s_client or cluster_k8s(lease.cluster), lease.size)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return lease


def ensure_workspace(session, user, cluster, k8s_client=None, now=None):
    """用户 workspace 惰性自动创建：每 用户+集群 唯一，默认容量 = 免费额度。"""
    require_enabled()
    if user is None:
        raise MyappException('workspace 必须指定归属用户')
    existing = get_workspace(session, user.id, cluster)
    if existing is not None:
        return existing
    return create_lease(session, user, '%s-workspace' % user.username, cluster,
                        size=workspace_free_gb(), is_workspace=True,
                        k8s_client=k8s_client, now=now)


def resize_lease(session, lease, new_size, k8s_client=None, now=None):
    """仅可扩容：结算旧容量段 → 更新容量 → 开新段 → 有 StorageClass 时在线 resize PVC。"""
    require_enabled()
    if lease.status != STATUS_ACTIVE:
        raise MyappException('存储盘状态 %s 不支持扩容' % lease.status)
    new_size = float(new_size)
    max_gb = storage_max_gb()
    if new_size > max_gb:
        raise MyappException('容量超过上限 %sG' % max_gb)
    if new_size <= float(lease.size or 0):
        raise MyappException('仅支持扩容：新容量必须大于当前容量 %sg' % lease.size)
    now = now or datetime.datetime.now()
    bill = create_bill_segment(session, lease, now)
    lease.size = new_size
    expand = lease.expand_dict
    expand['bill_start'] = _fmt(now)
    lease.expand = json.dumps(expand, ensure_ascii=False)
    if expand.get('backend') == 'storageclass':
        k8s = k8s_client or cluster_k8s(lease.cluster)
        k8s.v1.patch_namespaced_persistent_volume_claim(
            name=lease.pvc_name,
            namespace=storage_namespace(),
            body={'spec': {'resources': {'requests': {'storage': _size_gi(new_size)}}}},
        )
    session.commit()
    return bill


def release_lease(session, lease, k8s_client=None, now=None):
    """释放（删数据逃生口）：结算最后一段 → 删除 PVC/PV → 标记 released。"""
    require_enabled()
    if lease.status == STATUS_RELEASED:
        raise MyappException('存储盘已释放')
    now = now or datetime.datetime.now()
    bill = create_bill_segment(session, lease, now)
    k8s = k8s_client or cluster_k8s(lease.cluster)
    namespace = storage_namespace()
    _delete_or_missing(k8s.v1.delete_namespaced_persistent_volume_claim,
                       name=lease.pvc_name, namespace=namespace)
    expand = lease.expand_dict
    if expand.get('backend') == 'hostpath':
        _delete_or_missing(k8s.v1.delete_persistent_volume, name='%s-pv' % lease.pvc_name)
    expand['released_at'] = _fmt(now)
    lease.expand = json.dumps(expand, ensure_ascii=False)
    lease.status = STATUS_RELEASED
    session.commit()
    return bill
