import logging
import os

from flask import g  # 请求上下文对象，本模块的 api 视图运行在请求上下文中
from flask_appbuilder.baseviews import expose_api

from myapp import app, appbuilder
from myapp.utils.py.py_k8s import K8s

from .baseFormApi import (
    MyappFormRestApi
)

conf = app.config
logger = logging.getLogger(__name__)

# k8s 数量后缀 -> 折算系数（CPU 折算为核数，内存折算为 GB），顺序需长后缀在前
_QUANTITY_FACTORS = (
    ('Ki', 1 / (1024 ** 2)), ('Mi', 1 / 1024), ('Gi', 1), ('Ti', 1024),
    ('K', 1 / (1024 ** 2)), ('M', 1 / 1024), ('G', 1), ('T', 1024),
    ('m', 1 / 1000),
)


def _quantity_to_number(value):
    # get_node 返回的 cpu/memory/gpu 已是数值，兼容 k8s 原始数量串（如 16Gi、500m）
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    for suffix, factor in _QUANTITY_FACTORS:
        if text.endswith(suffix):
            return round(float(text[:-len(suffix)]) * factor, 2)
    return float(text)


def _cluster_kubeconfig_root():
    # 集群 kubeconfig 的公共父目录；无公共目录时回退 KUBECONFIG_ROOT 配置
    kubeconfig_dirs = {
        os.path.dirname(cluster.get('KUBECONFIG', ''))
        for cluster in conf.get('CLUSTERS', {}).values()
        if cluster.get('KUBECONFIG', '')
    }
    if kubeconfig_dirs:
        try:
            common_dir = os.path.commonpath(kubeconfig_dirs)
        except ValueError:
            common_dir = ''
        # 互不相干目录的公共前缀是 /，不是真实存放目录，不能当 kubeconfig 落盘根目录
        if common_dir and common_dir != '/':
            return common_dir
    return conf.get('KUBECONFIG_ROOT', '') or ''


def _cluster_nodes(cluster_name, cluster):
    # kubeconfig 缺失或文件不存在时 K8s 会回退到别的集群/集群内配置，把错集群的节点报成本集群，这里直接标不可达
    kubeconfig = cluster.get('KUBECONFIG', '')
    if not kubeconfig or not os.path.exists(kubeconfig):
        logger.error("集群 %s 的 kubeconfig 缺失或文件不存在: %s", cluster_name, kubeconfig)
        return False, []
    # 连接失败属于系统错误，记 ERROR 日志并返回不可达标注，不阻断其余集群
    try:
        k8s_client = K8s(kubeconfig)
        return True, k8s_client.get_node(raise_on_error=True)
    except Exception as e:
        logger.error("集群 %s 连接失败: %s", cluster_name, e)
        return False, []


# 多集群管理：集群列表与探活 API（集群增删改与注册入口由后续任务接入）
class Cluster_View(MyappFormRestApi):
    route_base = '/cluster/api'

    @expose_api(description="集群列表，含节点/资源总量与探活标注", url="/list", methods=["GET"])
    def cluster_list(self):
        result = []
        for cluster_name, cluster in conf.get('CLUSTERS', {}).items():
            item = {
                "name": cluster_name,
                "host": cluster.get('HOST', ''),
                "reachable": False,
                "ready": 0,
                "node_count": 0,
                "cpu_total": 0,
                "mem_total": 0,
                "gpu_total": 0,
            }
            reachable, all_node = _cluster_nodes(cluster_name, cluster)
            if not reachable:
                result.append(item)
                continue
            item.update({
                "reachable": True,
                "ready": sum(1 for node in all_node if node.get('status') == 'Ready'),
                "node_count": len(all_node),
                "cpu_total": round(sum(_quantity_to_number(node.get('cpu', 0)) for node in all_node), 2),
                "mem_total": round(sum(_quantity_to_number(node.get('memory', 0)) for node in all_node), 2),
                "gpu_total": round(sum(_quantity_to_number(node.get('gpu', 0)) for node in all_node), 2),
            })
            result.append(item)
        return result

    @expose_api(description="集群探活，返回节点明细", url="/probe/<cluster_name>", methods=["GET"])
    def cluster_probe(self, cluster_name):
        probe = {"name": cluster_name, "reachable": False, "nodes": []}
        cluster = conf.get('CLUSTERS', {}).get(cluster_name)
        if not cluster:
            return probe
        reachable, all_node = _cluster_nodes(cluster_name, cluster)
        probe["reachable"] = reachable
        probe["nodes"] = [
            {
                "ip": node.get('hostip', ''),
                "ready": node.get('status') == 'Ready',
                "cpu": _quantity_to_number(node.get('cpu', 0)),
                "gpu": _quantity_to_number(node.get('gpu', 0)),
            }
            for node in all_node
        ]
        return probe


appbuilder.add_api(Cluster_View)
