"""任务模板下游推荐（WP-J3：DOC-20 任务推荐 / 编排画布「智能推荐下游节点」）。

选型说明：推荐对象是平台私有的 Pipeline.dag_json 节点共现关系与 Job_Template.expand.rec_job_template
静态配置，规模小（纯 DB 聚合）、无通用开源推荐引擎可复用（引入召回/排序框架属于过度工程），
因此按平台胶水自研：
  1. 共现频率：遍历库内 Pipeline.dag_json，统计所有「upstream 节点 → 当前节点」的上下游转移次数；
  2. 静态推荐：读取当前 Job_Template.expand.rec_job_template（字符串或数组）；
  3. 融合排序：score = 归一化共现频率 + STATIC_WEIGHT * 静态推荐命中，排除自身后按分数倒序取 limit 个。
无共现/无静态配置属于预期内业务降级，返回空列表。
"""
import json
import logging

from myapp import db
from myapp.models.model_job import Job_Template, Pipeline

LOG = logging.getLogger(__name__)
STATIC_WEIGHT = 0.5


def _parse_json_field(raw, field_name, context):
    """解析 JSON 字段；损坏行记 warning 跳过（不影响其它 pipeline 的推荐结果）。"""
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError) as e:
        LOG.warning('任务推荐跳过非法 JSON：%s（%s）: %s', context, field_name, e)
        return None


def _count_transitions():
    """统计所有 Pipeline.dag_json 的上下游转移次数：{(upstream, downstream): count}。"""
    counts = {}
    rows = db.session.query(Pipeline.id, Pipeline.dag_json).all()
    for pipeline_id, dag_raw in rows:
        dag = _parse_json_field(dag_raw, 'dag_json', 'pipeline#%s' % pipeline_id)
        if not isinstance(dag, dict):
            continue
        for node_name, node in dag.items():
            if not isinstance(node, dict):
                continue
            upstream = node.get('upstream') or []
            if not isinstance(upstream, list):
                continue
            for up in upstream:
                up_name = str(up).strip() if up is not None else ''
                target = str(node_name).strip() if node_name is not None else ''
                if not up_name or not target or up_name == target:
                    continue
                key = (up_name, target)
                counts[key] = counts.get(key, 0) + 1
    return counts


def _static_recommendations(job_template_name):
    """读取 Job_Template.expand.rec_job_template 静态推荐（字符串或数组）。"""
    row = db.session.query(Job_Template.expand).filter_by(name=job_template_name).first()
    if row is None:
        return []
    expand = _parse_json_field(row[0], 'expand', 'job_template:%s' % job_template_name)
    if not isinstance(expand, dict):
        return []
    rec = expand.get('rec_job_template')
    if isinstance(rec, str):
        items = [rec]
    elif isinstance(rec, list):
        items = [str(item) for item in rec if isinstance(item, str)]
    else:
        return []
    result = []
    for item in items:
        name = item.strip()
        if name and name != job_template_name and name not in result:
            result.append(name)
    return result


def recommend_next(job_template_name, limit=5):
    """推荐 job_template_name 的下游任务模板（融合共现频率与静态 rec_job_template）。

    返回 [{'name': str, 'score': float, 'cooccurrence': int, 'static': bool}, ...]。
    """
    name = str(job_template_name or '').strip()
    if not name:
        raise ValueError('job_template_name 不能为空')
    try:
        limit = int(limit)
    except (TypeError, ValueError) as e:
        raise ValueError('limit 必须是正整数: %r' % (limit,)) from e
    if limit <= 0:
        raise ValueError('limit 必须是正整数: %r' % (limit,))
    counts = _count_transitions()
    downstream = {}
    for (up, target), count in counts.items():
        if up == name:
            downstream[target] = downstream.get(target, 0) + count
    static_names = _static_recommendations(name)
    max_count = max(downstream.values()) if downstream else 0
    candidates = set(downstream.keys()) | set(static_names)
    candidates.discard(name)
    ranked = []
    for candidate in candidates:
        count = downstream.get(candidate, 0)
        normalized = (count / max_count) if max_count else 0.0
        is_static = candidate in static_names
        score = normalized + (STATIC_WEIGHT if is_static else 0.0)
        ranked.append({
            'name': candidate,
            'score': round(score, 4),
            'cooccurrence': count,
            'static': is_static,
        })
    ranked.sort(key=lambda item: (-item['score'], -item['cooccurrence'], item['name']))
    return ranked[:limit]
