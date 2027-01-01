"""数据血缘接口（DOC-15，文档 B 节）：/blood/search/node、/blood/search/name、/blood/show/<node_id>。

数据来源：Marquez（OpenLineage 后端，见 utils/blood.py）；配置 BLOOD_JSON_PATH 时改读静态 JSON
（文件读不到/格式错误显式报错，不静默返回空集）。本视图只是 Marquez API 到文档 B 节响应结构的适配层。
"""
import logging

from flask import g, request
from flask_appbuilder.baseviews import expose_api
from flask_babel import gettext as __

from myapp import app, appbuilder
from myapp.utils import blood as blood_util
from myapp.utils.blood import MarquezClient, BloodBackendError
from .baseFormApi import MyappFormRestApi

conf = app.config
logger = logging.getLogger(__name__)

DEFAULT_DEPTH = 3
MAX_DEPTH = 20
SEARCH_CANDIDATE_LIMIT = 100
MAX_KEYWORD_MATCH = 5
DEFAULT_FOCUS_NODE = 'table_ods_user_log'


def _ok(result):
    return {'status': 0, 'message': 'success', 'result': result}


def _not_found(node_id):
    return {'status': -1, 'message': __('node_id [%s] 不存在或暂无详情' % node_id), 'result': {}}


def _parse_depth(raw):
    if raw in (None, ''):
        return DEFAULT_DEPTH
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValueError('depth_up/depth_down 必须为整数')
    return min(max(value, 0), MAX_DEPTH)


def _parse_limit(raw):
    if raw in (None, ''):
        return 20
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 20
    return min(max(value, 1), 100)


def _like_pattern(keyword):
    # Marquez /search 的 q 是 LIKE 模式：% 表示任意长、_ 表示单字符；候选结果返回后再按子串二次过滤
    return '%' + (keyword or '').strip() + '%'


def _subgraph_result(nodes, focus_id, node_type_zh=None, type_style=None):
    blood_nodes = [nodes[node_id] for node_id in sorted(nodes)]
    control = {
        'node_ops': ['detail', 'explore'],
        'direction': 'horizontal',
        'platform_color': blood_util.platform_color_map(nodes, type_style),
        'node_type_zh': blood_util.node_type_zh_map(nodes, node_type_zh),
        'focus_node_id': focus_id,
        'total': len(blood_nodes),
    }
    return {'blood': blood_nodes, 'control': control}


# ---------------------------------------------------------------------------
# 静态 JSON 分支（BLOOD_JSON_PATH）
# ---------------------------------------------------------------------------

def _static_default_focus(nodes):
    if not nodes:
        return ''
    preferred = conf.get('BLOOD_DEFAULT_NODE', DEFAULT_FOCUS_NODE)
    if preferred in nodes:
        return preferred
    return sorted(nodes)[0]


def static_subgraph(graph, node_id, keyword, depth_up, depth_down):
    nodes = graph['nodes']
    if node_id and node_id in nodes:
        return blood_util.prune_blood_graph(nodes, node_id, depth_up, depth_down), node_id
    # node_id 未命中时继续按 keyword 匹配；都未命中降级到默认焦点节点（文档 B.1）
    if keyword:
        matched = sorted(blood_util.keyword_match_nodes(nodes, keyword))
        if matched:
            merged = {}
            for mid in matched[:MAX_KEYWORD_MATCH]:
                merged = blood_util.merge_blood_graphs(
                    [merged, blood_util.prune_blood_graph(nodes, mid, depth_up, depth_down)])
            return merged, matched[0]
    focus = _static_default_focus(nodes)
    if not focus:
        return {}, ''
    return blood_util.prune_blood_graph(nodes, focus, depth_up, depth_down), focus


# ---------------------------------------------------------------------------
# Marquez 分支
# ---------------------------------------------------------------------------

def _lineage_or_empty(client, node_id, depth):
    """取节点血缘子图；节点不存在（Marquez 404）按"未命中"处理，其余错误上抛。"""
    try:
        return client.lineage(node_id, depth)
    except BloodBackendError as e:
        if e.status == 404:
            return []
        raise


def _live_default_focus(client):
    preferred = conf.get('BLOOD_DEFAULT_NODE', DEFAULT_FOCUS_NODE)
    results = client.search(_like_pattern(preferred), limit=10)
    ranked = blood_util.rank_search_results(results, preferred)
    if ranked:
        return ranked[0]['node_id']
    results = client.search('%', limit=1)
    for item in results:
        node_id = item.get('nodeId')
        if node_id:
            return node_id
    candidates = []
    for ns in client.namespaces():
        ns_name = ns.get('name') if isinstance(ns, dict) else str(ns)
        if not ns_name:
            continue
        for dataset in client.list_datasets(ns_name, limit=100):
            candidates.append('dataset:%s:%s' % (ns_name, dataset.get('name', '')))
        for job in client.list_jobs(ns_name, limit=100):
            candidates.append('job:%s:%s' % (ns_name, job.get('name', '')))
    return sorted(candidates)[0] if candidates else ''


def live_subgraph(client, node_id, keyword, depth_up, depth_down):
    depth = min(max(depth_up, depth_down, 1), MAX_DEPTH)
    if node_id:
        graph_nodes = _lineage_or_empty(client, node_id, depth)
        nodes = blood_util.marquez_graph_to_blood(graph_nodes)
        if node_id in nodes:
            return blood_util.prune_blood_graph(nodes, node_id, depth_up, depth_down), node_id
    if keyword:
        results = client.search(_like_pattern(keyword), limit=SEARCH_CANDIDATE_LIMIT)
        matched = blood_util.rank_search_results(results, keyword)
        if matched:
            graphs = []
            for node in matched[:MAX_KEYWORD_MATCH]:
                graph_nodes = _lineage_or_empty(client, node['node_id'], depth)
                graphs.append(blood_util.marquez_graph_to_blood(graph_nodes))
            merged = blood_util.merge_blood_graphs(graphs)
            focus = matched[0]['node_id']
            if focus not in merged:
                merged[focus] = dict(matched[0])
            return blood_util.prune_blood_graph(merged, focus, depth_up, depth_down), focus
    focus = _live_default_focus(client)
    if not focus:
        return {}, ''
    graph_nodes = _lineage_or_empty(client, focus, depth)
    nodes = blood_util.marquez_graph_to_blood(graph_nodes)
    if focus not in nodes:
        parsed = blood_util.parse_node_id(focus)
        if not parsed:
            return {}, focus
        nodes[focus] = blood_util.blood_node_for(parsed[0], parsed[1], parsed[2])
    return blood_util.prune_blood_graph(nodes, focus, depth_up, depth_down), focus


class Blood(MyappFormRestApi):
    route_base = '/blood'

    @expose_api(description="血缘节点搜索：按 node_id/keyword 返回相关子图与 layout control", url="/search/node", methods=["GET"])
    def search_node(self):
        keyword = (request.args.get('keyword') or request.args.get('name') or '').strip()
        node_id = (request.args.get('node_id') or '').strip()
        try:
            depth_up = _parse_depth(request.args.get('depth_up'))
            depth_down = _parse_depth(request.args.get('depth_down'))
        except ValueError as e:
            return {'status': 1, 'message': str(e), 'result': {}}

        static_path = conf.get('BLOOD_JSON_PATH')
        if static_path:
            graph = blood_util.load_static_graph(static_path)
            nodes, focus = static_subgraph(graph, node_id, keyword, depth_up, depth_down)
            return _ok(_subgraph_result(nodes, focus, graph['node_type_zh'], graph['type_style']))

        client = MarquezClient()
        nodes, focus = live_subgraph(client, node_id, keyword, depth_up, depth_down)
        return _ok(_subgraph_result(nodes, focus, blood_util.default_node_type_zh()))

    @expose_api(description="血缘节点名称自动补全：完全相等 > 起始匹配 > 其他", url="/search/name", methods=["GET"])
    def search_name(self):
        keyword = (request.args.get('keyword') or request.args.get('q') or '').strip()
        limit = _parse_limit(request.args.get('limit'))

        static_path = conf.get('BLOOD_JSON_PATH')
        if static_path:
            graph = blood_util.load_static_graph(static_path)
            return _ok(blood_util.build_node_options(graph['nodes'], keyword, limit))

        if not keyword:
            return _ok({'options': [], 'total': 0})
        client = MarquezClient()
        results = client.search(_like_pattern(keyword), limit=SEARCH_CANDIDATE_LIMIT)
        nodes = {}
        for item in results:
            node = blood_util.blood_node_from_search_result(item)
            if node is not None:
                nodes[node['node_id']] = node
        return _ok(blood_util.build_node_options(nodes, keyword, limit))

    @expose_api(description="血缘节点详情（按 tab/group 组织，附 _meta）", url="/show/<path:node_id>", methods=["GET"])
    def show(self, node_id):
        static_path = conf.get('BLOOD_JSON_PATH')
        if static_path:
            graph = blood_util.load_static_graph(static_path)
            node = graph['nodes'].get(node_id)
            detail = graph['details'].get(node_id)
            if not node or detail is None:
                return _not_found(node_id)
            result = dict(detail)
            result['_meta'] = blood_util.node_meta(node)
            return _ok(result)

        parsed = blood_util.parse_node_id(node_id)
        if not parsed:
            return _not_found(node_id)
        kind, namespace, name = parsed
        client = MarquezClient()
        if kind == 'dataset':
            data = client.get_dataset(namespace, name)
            if not data:
                return _not_found(node_id)
            node = blood_util.blood_node_for(kind, namespace, name, data)
            detail = blood_util.dataset_detail_tabs(node, data)
        else:
            data = client.get_job(namespace, name)
            if not data:
                return _not_found(node_id)
            node = blood_util.blood_node_for(kind, namespace, name, data)
            detail = blood_util.job_detail_tabs(node, data)
        result = dict(detail)
        result['_meta'] = blood_util.node_meta(node)
        return _ok(result)

    @expose_api(description="同步平台血缘事件到 Marquez（OpenLineage 事件上报，仅管理员）", url="/sync", methods=["POST"])
    def sync(self):
        if not g.user.is_admin():
            return {'status': 1, 'message': __('仅管理员可同步血缘'), 'result': {}}
        events = blood_util.build_events()
        count = blood_util.emit_lineage_events(events)
        return _ok({'event_count': count})


appbuilder.add_api(Blood)
