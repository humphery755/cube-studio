"""存储盘制备（L38-2）：pvc/nfs 之外的存储类型走 k8s StorageClass + CSI 动态制备。

平台只声明 PVC（claimName=存储盘名），实际卷由集群侧 CSI 驱动制备（ceph-csi / gluster-csi / 云厂商 CSI），
不写 in-tree 卷插件。凭证与桶信息放 Storage.expand：
  storage_class（必填）：集群已装的 CSI StorageClass 名
  access_mode（默认 ReadWriteMany）
  annotations（可选 dict，CSI 参数注解）
  namespace（默认 conf.STORAGE_NAMESPACE，默认 pipeline）
"""
import json

CSI_STORAGE_TYPES = ('cfs', 'oss', 'cos', 'nas', 'glusterfs', 'cephfs', 's3')


def _expand(storage):
    expand = getattr(storage, 'expand', None)
    if not expand:
        return {}
    if isinstance(expand, dict):
        return expand
    return json.loads(expand)


def pvc_spec(storage):
    """校验并返回 PVC 声明参数（缺 storage_class/capacity 显式报错）。"""
    expand = _expand(storage)
    storage_class = (expand.get('storage_class') or '').strip()
    if not storage_class:
        raise ValueError('存储类型 %s 需要配置 storage_class（集群 CSI StorageClass）' % storage.type)
    capacity = (getattr(storage, 'capacity', '') or '').strip()
    if not capacity:
        raise ValueError('存储类型 %s 需要填写容量 capacity（如 100Gi）' % storage.type)
    from myapp import conf
    return {
        'name': storage.name,
        'namespace': expand.get('namespace') or conf.get('STORAGE_NAMESPACE', 'pipeline'),
        'storage_class': storage_class,
        'capacity': capacity,
        'access_mode': expand.get('access_mode') or 'ReadWriteMany',
        'annotations': expand.get('annotations') or {},
    }


def build_pvc_object(storage):
    from kubernetes import client
    spec = pvc_spec(storage)
    metadata = client.V1ObjectMeta(
        name=spec['name'], namespace=spec['namespace'],
        annotations=spec['annotations'] or None,
    )
    pvc_spec_obj = client.V1PersistentVolumeClaimSpec(
        access_modes=[spec['access_mode']],
        storage_class_name=spec['storage_class'],
        resources=client.V1ResourceRequirements(requests={'storage': spec['capacity']}),
    )
    return client.V1PersistentVolumeClaim(
        api_version='v1', kind='PersistentVolumeClaim', metadata=metadata, spec=pvc_spec_obj)


def ensure_pvc(storage, k8s_client=None):
    """确保 CSI PVC 存在（已存在直接返回；其他错误显式上抛）。"""
    from kubernetes.client.rest import ApiException
    from myapp.utils.py.py_k8s import K8s
    pvc = build_pvc_object(storage)
    k8s_client = k8s_client or K8s()
    namespace = pvc.metadata.namespace
    try:
        return k8s_client.v1.read_namespaced_persistent_volume_claim(pvc.metadata.name, namespace)
    except ApiException as e:
        if e.status != 404:
            raise
    return k8s_client.v1.create_namespaced_persistent_volume_claim(namespace, pvc)
