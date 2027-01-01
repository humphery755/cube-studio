import json
import logging
import os
import re

from flask import g, request  # 请求上下文对象，本模块的 api 视图运行在请求上下文中
from flask_appbuilder.baseviews import expose_api

from myapp import app, appbuilder, db
from myapp.models.model_team import Project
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


def _validate_cluster_name(name, existing=()):
    # 集群名同时是 kubeconfig 文件名与 CLUSTERS 的键：限字母数字中划线，防路径穿越与空文件名
    if not name or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9\-]*', name) or name.endswith('-'):
        return False, "集群名不能为空，且只能由字母、数字、中划线组成（以字母或数字开头和结尾）"
    if name in existing:
        return False, f"集群名 {name} 已存在"
    return True, ""


def _cluster_kubeconfig_path(root, name):
    os.makedirs(root, exist_ok=True)
    return os.path.join(root, f"{name}-kubeconfig")


def _cluster_nodes(cluster_name, cluster):
    # kubeconfig 缺失或文件不存在时 K8s 会回退到别的集群/集群内配置，把错集群的节点报成本集群，这里直接标不可达
    kubeconfig = cluster.get('KUBECONFIG', '')
    if not kubeconfig or not os.path.exists(kubeconfig):
        logger.error("集群 %s 的 kubeconfig 缺失或文件不存在: %s", cluster_name, kubeconfig)
        return False, []
    # 存在但内容为空与缺失同害（回退探测集群内配置），与登记侧同口径验内容非空；二进制读避免解码异常
    try:
        with open(kubeconfig, 'rb') as f:
            has_content = bool(f.read().strip())
    except OSError as e:
        logger.error("集群 %s 的 kubeconfig 读取失败: %s", cluster_name, type(e).__name__)
        return False, []
    if not has_content:
        logger.error("集群 %s 的 kubeconfig 文件内容为空: %s", cluster_name, kubeconfig)
        return False, []
    # 连接失败属于系统错误，记 ERROR 日志并返回不可达标注，不阻断其余集群
    try:
        k8s_client = K8s(kubeconfig)
        return True, k8s_client.get_node(raise_on_error=True)
    except Exception as e:
        # 异常串可能带上 kubeconfig 原文（如 PyYAML 解析错误的出错行），日志只留异常类型名
        logger.error("集群 %s 连接失败: %s", cluster_name, type(e).__name__)
        return False, []


def _cluster_referenced(name):
    # 删除前的只读引用检查：任一项目组（type=org）的 expand.cluster 指向该集群即在用；
    # expand 损坏无法核实引用时按被引用处理——删除是破坏性操作，不可凭存疑数据放行
    rows = db.session.query(Project).filter(Project.type == 'org').all()
    for row in rows:
        try:
            expand = json.loads(row.expand) if row.expand else {}
            if expand.get('cluster') == name:
                return True
        except (ValueError, AttributeError):
            logger.error("项目组 %s 的 expand 无法解析，删除集群 %s 前无法核实引用，按被引用保护处理", row.name, name)
            return True
    return False


# 多集群管理 API：集群列表、探活、登记、编辑与删除
class Cluster_View(MyappFormRestApi):
    route_base = '/cluster/api'

    @expose_api(description="集群列表，含节点/资源总量与探活标注", url="/list", methods=["GET"])
    def cluster_list(self):
        result = []
        for cluster_name, cluster in conf.get('CLUSTERS', {}).items():
            item = {
                "name": cluster_name,
                "host": cluster.get('HOST', ''),
                "cluster_type": cluster.get('CLUSTER_TYPE', 'standard'),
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

    def _do_add(self, data, root, replace=False):
        # 登记与编辑共用：校验 → 落盘 → get_node 真值探活 → 失败回滚/恢复 → 成功写运行时配置
        name = data.get('name', '')
        clusters = conf.get('CLUSTERS', {})
        ok, reason = _validate_cluster_name(name)
        if not ok:
            return {"ok": False, "message": reason}
        if replace:
            if name not in clusters:
                return {"ok": False, "message": f"集群 {name} 不存在，无法编辑"}
        elif name in clusters:
            return {"ok": False, "message": f"集群名 {name} 已存在"}
        kubeconfig = data.get('kubeconfig', '')
        if not isinstance(kubeconfig, str) or not kubeconfig.strip():
            # 非 str（如 JSON null/对象）写盘会抛 TypeError 留下空孤儿文件，空内容会让 K8s 回退探测集群内配置
            return {"ok": False, "message": "kubeconfig 必须为非空字符串，拒绝登记"}
        host = data.get('host', '')
        if not isinstance(host, str) or not host.strip():
            # 空白 host 会注册成 HOST=''，击穿消费方 .get('HOST', request.host) 的默认链接前缀（UI 端本就必填）
            return {"ok": False, "message": "host 不能为空，拒绝登记"}
        cluster_type = data.get('cluster_type') or ''
        if cluster_type and cluster_type not in ('standard', 'edge', 'serverless'):
            return {"ok": False, "message": "cluster_type 只能是 standard / edge / serverless"}
        path = _cluster_kubeconfig_path(root, name)
        old_content = None
        if replace and os.path.exists(path):
            with open(path) as f:
                old_content = f.read()
        with open(path, 'w') as f:
            f.write(kubeconfig)
        try:
            K8s(path).get_node(raise_on_error=True)
        except Exception as e:
            # 异常串可能带上 kubeconfig 原文（如 PyYAML 解析错误的出错行），日志与响应只留异常类型名
            logger.error("集群 %s 探活失败: %s", name, type(e).__name__)
            if replace and old_content is not None:
                with open(path, 'w') as f:
                    f.write(old_content)  # 编辑失败恢复原 kubeconfig，不留坏文件
            else:
                os.remove(path)  # 登记失败回滚删除
            return {"ok": False, "message": f"集群 {name} 探活失败，已回滚: {type(e).__name__}"}
        entry = {"NAME": name, "KUBECONFIG": path, "HOST": data.get('host', '')}
        if cluster_type:
            entry["CLUSTER_TYPE"] = cluster_type
        if replace:
            conf.setdefault('CLUSTERS', {})[name].update(entry)  # 编辑只覆盖这些键，保留 SERVICE_DOMAIN 等消费方在用的键
        else:
            conf.setdefault('CLUSTERS', {})[name] = entry
        return {"ok": True, "message": "success",
                "config_manual_steps": "手动持久化步骤：在 config.py 的 CLUSTERS 补该键 + 重建 configmap kubernetes-config(infra/pipeline/automl 三 ns) + 为新集群部署 kubeflow-watch(ENVIRONMENT=该集群名)。"}

    @expose_api(description="登记新集群：落盘 kubeconfig 并探活，失败自动回滚删除", url="/add", methods=["POST"])
    def cluster_add(self):
        if not g.user.is_admin():
            return {"ok": False, "message": "仅管理员可登记集群"}
        root = _cluster_kubeconfig_root()
        if not root:
            return {"ok": False, "message": "未找到可用的 kubeconfig 存放目录，拒绝登记集群"}
        data = request.get_json(silent=True) or {}
        return self._do_add(data, root)

    @expose_api(description="编辑集群：覆盖 kubeconfig 并探活，失败恢复编辑前文件", url="/edit", methods=["POST"])
    def cluster_edit(self):
        if not g.user.is_admin():
            return {"ok": False, "message": "仅管理员可编辑集群"}
        root = _cluster_kubeconfig_root()
        if not root:
            return {"ok": False, "message": "未找到可用的 kubeconfig 存放目录，拒绝编辑集群"}
        data = request.get_json(silent=True) or {}
        return self._do_add(data, root, replace=True)

    @expose_api(description="删除集群：被项目组引用或运行环境在用时拒绝，仅物理删除受控目录下的 kubeconfig 并下线运行时配置",
                url="/delete", methods=["POST"])
    def cluster_delete(self, name=''):
        if not g.user.is_admin():
            return {"ok": False, "message": "仅管理员可删除集群"}
        if not name:
            name = (request.get_json(silent=True) or {}).get('name', '')
        ok, reason = _validate_cluster_name(name)
        if not ok:
            return {"ok": False, "message": reason}
        if name == conf.get('ENVIRONMENT', ''):
            # py_k8s 无参构造时按 ENVIRONMENT 回退取 kubeconfig，删掉运行环境集群会破坏该链路
            return {"ok": False, "message": f"集群 {name} 是当前运行环境（ENVIRONMENT）所在集群，删除会破坏 py_k8s 的运行时回退链路，禁止删除"}
        if _cluster_referenced(name):
            return {"ok": False, "message": f"集群 {name} 仍被项目组引用（项目组 expand.cluster 指向该集群），请先在项目组管理中改绑其他集群后再删除"}
        root = _cluster_kubeconfig_root()
        path = conf.get('CLUSTERS', {}).get(name, {}).get('KUBECONFIG', '')
        if not path and not root:
            return {"ok": False, "message": f"集群 {name} 无运行时 kubeconfig 配置，且未找到受控存放目录，无法定位删除目标"}
        if not path:
            # 删除是只减不加的操作：直接拼受控路径，不走 _cluster_kubeconfig_path（它会 makedirs 建目录）
            path = os.path.join(root, f"{name}-kubeconfig")
        # 只允许物理删除平台自己落盘的 root/<name>-kubeconfig，其余路径交运维手动清理
        if not root or os.path.abspath(path) != os.path.join(os.path.abspath(root), f"{name}-kubeconfig"):
            return {"ok": False, "message": f"集群 {name} 的 kubeconfig 不在受控目录（{root or '未找到'}）下，平台不删除任意路径的凭证文件，请运维手动清理: {path}"}
        message = f"集群 {name} 已删除"
        if os.path.exists(path):
            try:
                os.remove(path)
            except OSError as e:
                logger.error("集群 %s 的 kubeconfig 删除失败: %s", name, type(e).__name__)
                return {"ok": False, "message": f"集群 {name} 的 kubeconfig 删除失败: {type(e).__name__}"}
        else:
            message = f"集群 {name} 的 kubeconfig 文件本就不存在，仅下线运行时配置"
        conf.get('CLUSTERS', {}).pop(name, None)
        return {"ok": True, "message": message + "。手动持久化步骤：在 config.py 的 CLUSTERS 删掉该键 + 重建 configmap kubernetes-config(infra/pipeline/automl 三 ns) + 下线该集群的 kubeflow-watch，否则重启后会随配置恢复回来。"}


appbuilder.add_api(Cluster_View)
