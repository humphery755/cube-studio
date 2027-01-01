"""算力租赁 / 存储租赁工具包（WP-B2）。"""
from myapp import app
from myapp.exceptions import MyappException
from myapp.utils.py.py_k8s import K8s

conf = app.config


def require_enabled():
    """租赁功能开关：未开启时显式拒绝（不是静默隐藏）。"""
    if not conf.get('ENABLE_RENTAL', False):
        raise MyappException('算力租赁功能未开启（ENABLE_RENTAL=False）')


def cluster_k8s(cluster_name):
    """按集群名构造 k8s 客户端；集群未登记显式拒绝，连接失败原样上抛。"""
    cluster = (conf.get('CLUSTERS', {}) or {}).get(cluster_name)
    if not cluster:
        raise MyappException('集群 %s 不存在' % cluster_name)
    return K8s(cluster.get('KUBECONFIG', ''), cluster_name=cluster_name)
