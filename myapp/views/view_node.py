import logging
import os

from flask import g, request
from flask_appbuilder.baseviews import expose_api

from myapp import app, appbuilder
from myapp.utils import tenant
from myapp.utils.py.py_k8s import K8s

from .baseFormApi import (
    MyappFormRestApi
)

conf = app.config
logger = logging.getLogger(__name__)

# G2-1 机器管理：节点 label 编辑白名单（调度链路事实标准标签，见 04-管理.md G2-1）
# org=资源组、gpu-type=卡型、share/train=任务共享/训练场景布尔、rdma/vgpu=异构布尔开关
# 边缘集群（KubeEdge）接入后补 serving/notebook/gpu/cpu 场景标签与 node-role.kubernetes.io/edge（必须空值）
# taint 管理与其余标签由运维/install 脚本维护，不在此白名单内
NODE_LABEL_KEYS = ('org', 'gpu-type', 'share', 'train', 'rdma', 'vgpu', 'serving', 'notebook', 'gpu', 'cpu',
                   'node-role.kubernetes.io/edge')

_GPU_RESOURCE = 'nvidia.com/gpu'


def _quantity_to_number(value):
    # 节点容量/allocatable 一般是 k8s 数量串（16Gi/500m），统一折算成可展示的核数/GB/卡数
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value).strip()
    for suffix, factor in (('Ki', 1/(1024**2)), ('Mi', 1/1024), ('Gi', 1), ('Ti', 1024),
                           ('K', 1/(1024**2)), ('M', 1/1024), ('G', 1), ('T', 1024), ('m', 1/1000)):
        if text.endswith(suffix):
            return str(round(float(text[:-len(suffix)]) * factor, 2))
    return text


def _node_to_row(node):
    """v1.Node 对象 → 平台节点表格行：名称/角色/标签/污点/状态/CPU·内存·GPU 容量与 allocatable。"""
    meta = node.metadata
    labels = meta.labels or {}
    roles = [k.split('/')[-1] for k in labels if str(k).startswith('node-role.kubernetes.io/')]
    taints = [{"key": t.key, "value": t.value or '', "effect": t.effect} for t in (node.spec.taints or [])]
    ready = any(c.type == 'Ready' and c.status == 'True' for c in (node.status.conditions or []))
    cap = node.status.capacity or {}
    alloc = node.status.allocatable or {}
    return {
        "name": meta.name,
        "roles": roles or ['worker'],
        "labels": labels,
        "taints": taints,
        "status": 'Ready' if ready else 'NotReady',
        "cpu_capacity": _quantity_to_number(cap.get('cpu', '0')),
        "cpu_alloc": _quantity_to_number(alloc.get('cpu', '0')),
        "mem_capacity": _quantity_to_number(cap.get('memory', '0')),
        "mem_alloc": _quantity_to_number(alloc.get('memory', '0')),
        "gpu_capacity": _quantity_to_number(cap.get(_GPU_RESOURCE, '0')),
        "gpu_alloc": _quantity_to_number(alloc.get(_GPU_RESOURCE, '0')),
    }


def _cluster_nodes(cluster):
    """读取单集群节点；连接失败记 ERROR 返回 (False, [])，不阻断其余集群。"""
    kubeconfig = cluster.get('KUBECONFIG', '')
    if not kubeconfig or not os.path.exists(kubeconfig):
        logger.error("集群 kubeconfig 缺失或文件不存在")
        return False, []
    try:
        with open(kubeconfig, 'rb') as f:
            has_content = bool(f.read().strip())
    except OSError as e:
        logger.error("集群 kubeconfig 读取失败: %s", type(e).__name__)
        return False, []
    if not has_content:
        logger.error("集群 kubeconfig 文件内容为空")
        return False, []
    try:
        k8s_client = K8s(kubeconfig)
        raw_nodes = k8s_client.v1.list_node().items or []
        return True, [_node_to_row(node) for node in raw_nodes]
    except Exception as e:
        logger.error("集群连接失败: %s", type(e).__name__)
        return False, []


# 机器管理 API：列表实时读 k8s 节点；label 编辑（消费 py_k8s.label_node 同源链路）
class Node_View(MyappFormRestApi):
    route_base = '/node/api'

    @expose_api(description="节点列表：实时读取各集群节点（名称/角色/标签/污点/容量与 allocatable）", url="/list", methods=["GET"])
    def node_list(self):
        if not g.user.is_admin():
            return {"ok": False, "message": "仅管理员可查看机器资源"}
        result = []
        for cluster_name, cluster in conf.get('CLUSTERS', {}).items():
            item = {"name": cluster_name, "reachable": False, "nodes": []}
            reachable, rows = _cluster_nodes(cluster)
            if not reachable:
                result.append(item)
                continue
            # 多租户：租户管理员只看本租户资源组（org 标签）的机器；开关关/系统管理员不变
            rows = [row for row in rows if tenant.node_in_tenant(row.get('labels'), g.user)]
            item.update({"reachable": True, "nodes": rows})
            result.append(item)
        return result

    @expose_api(description="节点 label 编辑：白名单标签写入节点（org/gpu-type/share/train/rdma/vgpu）", url="/labels", methods=["POST"])
    def node_labels(self):
        if not g.user.is_admin():
            return {"ok": False, "message": "仅管理员可编辑节点标签"}
        data = request.get_json(silent=True) or {}
        cluster_name = data.get('cluster', '')
        node_name = data.get('name', '')
        labels = data.get('labels', {})
        cluster = conf.get('CLUSTERS', {}).get(cluster_name)
        if not cluster:
            return {"ok": False, "message": f"集群 {cluster_name} 不存在"}
        if not node_name:
            return {"ok": False, "message": "节点名不能为空"}
        if not isinstance(labels, dict) or not labels:
            return {"ok": False, "message": "labels 必须为非空对象"}
        unknown = set(labels) - set(NODE_LABEL_KEYS)
        if unknown:
            return {"ok": False, "message": f"标签键不在白名单内，仅可编辑: {', '.join(NODE_LABEL_KEYS)}"}
        # 空值标签（如 node-role.kubernetes.io/edge）必须以空字符串写入，None 不能变成 "None"
        body = {"metadata": {"labels": {k: ('' if v is None else str(v)) for k, v in labels.items()}}}
        try:
            k8s_client = K8s(cluster.get('KUBECONFIG', ''))
            if tenant.multi_tenant_enabled() and not tenant.is_system_user(g.user):
                current = (k8s_client.v1.read_node(node_name).metadata.labels or {})
                if not tenant.node_in_tenant(current, g.user):
                    return {"ok": False, "message": "多租户开启后只能编辑本租户资源组的机器"}
                if 'org' in body['metadata']['labels'] and body['metadata']['labels']['org'] != g.user.org:
                    return {"ok": False, "message": "多租户开启后不能把机器改到其他资源组"}
            k8s_client.v1.patch_node(node_name, body)
        except Exception as e:
            logger.error("节点 %s 标签写入失败: %s", node_name, type(e).__name__)
            return {"ok": False, "message": f"节点 {node_name} 标签写入失败: {type(e).__name__}"}
        return {"ok": True, "message": f"节点 {node_name} 标签已更新: {', '.join(labels)}"}


appbuilder.add_api(Node_View)