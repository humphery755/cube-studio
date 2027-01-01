"""数据血缘（DOC-15）：OpenLineage 事件上报 + Marquez 血缘后端查询适配。

选型（2027-01-01 开源选型）：OpenLineage（Apache-2.0，事件标准，schemaURL 见
https://openlineage.io/spec/2-0-2/OpenLineage.json）+ Marquez（Apache-2.0，后端存储与查询）。
本模块只做两件事：
1. 把平台库内实体（库表/指标/维表/数据集/SQLLab 查询/ETL 任务流/训练任务流/模型/推理服务）
   转成 OpenLineage DatasetEvent / RunEvent（START+COMPLETE，含 ParentRunFacet），POST 到
   Marquez ``/api/v1/lineage``——平台侧不建血缘图引擎，图存储与遍历在 Marquez；
2. 封装 Marquez REST API（``/api/v1/lineage?nodeId=&depth=``、``/api/v1/search``、dataset/job 详情），
   并把结果适配成文档 B 节（通用血缘链路接口）要求的节点结构，供 view_blood 输出。

部署清单见 install/kubernetes/marquez/；Marquez 不可达/返回非 200 一律显式抛错（不静默降级）。
"""
import datetime
import json
import re
import uuid

import requests

from myapp import app, db

conf = app.config

# 任务命名空间（OpenLineage Job namespace）
BLOOD_NAMESPACE = 'cube-studio'
# 数据集命名空间（按平台实体类型区分，Marquez nodeId 形如 dataset:<namespace>:<name>）
NS_METADATA = 'cube-studio.metadata'
NS_METRIC = 'cube-studio.metric'
NS_DIMENSION = 'cube-studio.dimension'
NS_DATASET = 'cube-studio.dataset'
NS_MODEL = 'cube-studio.model'
NS_INFERENCE = 'cube-studio.inference'

PRODUCER = 'https://github.com/tencentmusic/cube-studio'
RUN_EVENT_SCHEMA_URL = 'https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent'
DATASET_EVENT_SCHEMA_URL = 'https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/DatasetEvent'
PARENT_FACET_SCHEMA_URL = 'https://openlineage.io/spec/facets/1-2-0/ParentRunFacet.json#/$defs/ParentRunFacet'

# dataset 命名空间 -> (node_type, platform, 中文名)
NAMESPACE_TYPES = {
    NS_METADATA: ('table', '元数据', '库表'),
    NS_METRIC: ('metric', '元数据', '指标'),
    NS_DIMENSION: ('dimension', '元数据', '维表'),
    NS_DATASET: ('dataset', '数据集', '数据集'),
    NS_MODEL: ('model', '模型', '模型'),
    NS_INFERENCE: ('inference_service', '推理服务', '推理服务'),
}

# job 名称前缀 -> (node_type, platform, 中文名)
JOB_PREFIX_TYPES = (
    ('sqllab.', ('sqllab_query', 'SQLLab', 'SQL查询')),
    ('etl_pipeline.', ('etl_pipeline', '数据ETL', 'ETL任务流')),
    ('etl_task.', ('etl_task', '数据ETL', 'ETL任务')),
    ('pipeline.', ('pipeline', '训练任务流', '训练任务流')),
    ('task.', ('task', '训练任务流', '训练任务')),
    ('inference_deploy.', ('inference_deploy', '推理服务', '推理部署')),
)

# 节点类型样式（前端图例/着色，与文档 B 节 control.platform_color / node_type_zh 同源）
NODE_TYPE_STYLE = {
    'table': {'color': '#4E79A7', 'shape': 'rect'},
    'metric': {'color': '#F28E2B', 'shape': 'diamond'},
    'dimension': {'color': '#59A14F', 'shape': 'rect'},
    'dataset': {'color': '#76B7B2', 'shape': 'round-rect'},
    'sqllab_query': {'color': '#E15759', 'shape': 'ellipse'},
    'etl_pipeline': {'color': '#9C755F', 'shape': 'rect'},
    'etl_task': {'color': '#B07AA1', 'shape': 'round-rect'},
    'pipeline': {'color': '#EDC948', 'shape': 'rect'},
    'task': {'color': '#FF9DA7', 'shape': 'round-rect'},
    'model': {'color': '#499894', 'shape': 'diamond'},
    'inference_service': {'color': '#86BCB6', 'shape': 'ellipse'},
    'inference_deploy': {'color': '#79706E', 'shape': 'ellipse'},
    'job': {'color': '#BAB0AC', 'shape': 'round-rect'},
    'dataset_other': {'color': '#D4A6C8', 'shape': 'round-rect'},
}


class BloodBackendError(RuntimeError):
    """Marquez/OpenLineage 后端错误（系统错误，调用方直接上抛）。"""

    def __init__(self, message, status=None, body=None):
        super(BloodBackendError, self).__init__(message)
        self.status = status
        self.body = body


# ---------------------------------------------------------------------------
# SQL 表引用解析（轻量词法，覆盖平台模板/SQLLab 常见语句）
# ---------------------------------------------------------------------------

_SQL_KEYWORDS = {
    'select', 'from', 'where', 'join', 'inner', 'left', 'right', 'full', 'outer', 'cross', 'on',
    'as', 'and', 'or', 'not', 'in', 'exists', 'table', 'dual', 'values', 'set', 'with', 'union',
    'all', 'by', 'group', 'order', 'having', 'limit', 'insert', 'into', 'overwrite', 'create',
    'replace', 'drop', 'alter', 'delete', 'update', 'using', 'lateral', 'view', 'unnest', 'distinct',
}
_SQL_IDENT = r'[`"]?[A-Za-z_][\w$]*[`"]?'
_SQL_TABLE_REF = r'(%s(?:\.%s)?)' % (_SQL_IDENT, _SQL_IDENT)


def _strip_sql_literals(sql):
    """去掉注释与单引号字符串字面量，避免把字面量里的 from/表名误判为表引用。"""
    sql = re.sub(r'/\*.*?\*/', ' ', sql, flags=re.S)
    sql = re.sub(r'--[^\n]*', ' ', sql)
    sql = re.sub(r"'([^']|'')*'", "''", sql)
    return sql


def _normalize_table_ref(ref):
    parts = [p.strip().strip('`"[]').strip().lower() for p in str(ref).split('.')]
    return '.'.join(p for p in parts if p)


def extract_sql_tables(sql):
    """解析 SQL 的读表（FROM/JOIN）与写表（INSERT INTO / CREATE TABLE）。

    返回 (reads, writes)：元素为去引号小写的 'db.table' 或 'table'，去重保序。
    CTE（WITH x AS (...)）名不作为表引用；CREATE TEMP/TEMPORARY 临时表不计入写表。
    """
    if not sql or not str(sql).strip():
        return [], []
    text = _strip_sql_literals(str(sql))
    cte_names = set()
    for m in re.finditer(r'(?i)(?:\bwith\b|,)\s*(' + _SQL_IDENT + r')\s*(?:\([^)]*\))?\s+as\s*\(', text):
        cte_names.add(_normalize_table_ref(m.group(1)))
    reads, writes = [], []
    for m in re.finditer(r'(?i)\b(?:from|join)\s+' + _SQL_TABLE_REF, text):
        name = _normalize_table_ref(m.group(1))
        if not name or name in _SQL_KEYWORDS or name.split('.')[-1] in _SQL_KEYWORDS:
            continue
        if name in cte_names or name.split('.')[-1] in cte_names:
            continue
        reads.append(name)
    for m in re.finditer(r'(?i)\binsert\s+(?:overwrite\s+|ignore\s+)?(?:into\s+)?(?:table\s+)?' + _SQL_TABLE_REF, text):
        name = _normalize_table_ref(m.group(1))
        if name and name not in _SQL_KEYWORDS:
            writes.append(name)
    for m in re.finditer(r'(?i)\bcreate\s+(?:or\s+replace\s+)?((?:external\s+|temporary\s+|temp\s+)?)table\s+(?:if\s+not\s+exists\s+)?' + _SQL_TABLE_REF, text):
        if 'temp' in m.group(1).lower():
            continue
        name = _normalize_table_ref(m.group(2))
        if name and name not in _SQL_KEYWORDS:
            writes.append(name)
    return _dedup(reads), _dedup(writes)


def _dedup(items):
    seen, out = set(), []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _json_dict(text, owner):
    """解析平台 JSON 文本列；损坏数据带上实体信息显式报错（不静默吞）。"""
    if not text:
        return {}
    if isinstance(text, dict):
        return text
    try:
        value = json.loads(text)
    except (TypeError, ValueError) as e:
        raise ValueError('血缘构建：%s 的 JSON 字段解析失败（%s）' % (owner, e))
    return value if isinstance(value, dict) else {}


# ---------------------------------------------------------------------------
# OpenLineage 事件构建
# ---------------------------------------------------------------------------

def _now_iso():
    return datetime.datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'


def _stable_run_id(*parts):
    """确定性 runId：同一实体状态重复同步幂等（不重复产生 run），状态变化才生成新 run。"""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, '|'.join(str(p) for p in parts)))


def _dataset_ref(namespace, name):
    return {'namespace': namespace, 'name': name}


def _dataset_event(event_time, namespace, name):
    return {
        'eventTime': event_time,
        'producer': PRODUCER,
        'schemaURL': DATASET_EVENT_SCHEMA_URL,
        'dataset': {'namespace': namespace, 'name': name, 'facets': {}},
    }


def _parent_facet(parent):
    namespace, job_name, run_id = parent
    return {
        '_producer': PRODUCER,
        '_schemaURL': PARENT_FACET_SCHEMA_URL,
        'run': {'runId': run_id},
        'job': {'namespace': namespace, 'name': job_name},
    }


def _run_events(event_time, job_namespace, job_name, run_id, inputs, outputs, parent=None):
    inputs = [dict(_dataset_ref(r['namespace'], r['name'])) for r in sorted(inputs, key=lambda x: (x['namespace'], x['name']))]
    outputs = [dict(_dataset_ref(r['namespace'], r['name'])) for r in sorted(outputs, key=lambda x: (x['namespace'], x['name']))]
    run_facets = {'parent': _parent_facet(parent)} if parent else {}
    events = []
    for event_type in ('START', 'COMPLETE'):
        events.append({
            'eventType': event_type,
            'eventTime': event_time,
            'producer': PRODUCER,
            'schemaURL': RUN_EVENT_SCHEMA_URL,
            'job': {'namespace': job_namespace, 'name': job_name},
            'run': {'runId': run_id, 'facets': run_facets},
            'inputs': inputs,
            'outputs': outputs,
        })
    return events


def _table_dataset_name(database, table):
    table = (table or '').strip()
    database = (database or '').strip()
    if table and database and not table.lower().startswith(database.lower() + '.'):
        return '%s.%s' % (database, table)
    return table


def _model_dataset_name(model):
    version = (model.version or '').strip()
    return '%s:%s' % (model.name, version) if version else (model.name or '')


def _parse_id_list(text):
    return [int(x) for x in re.findall(r'\d+', str(text or ''))]


def _time_key(*values):
    """把实体的更新时间组装进 runId 种子（None/空统一转空串）。"""
    return '|'.join(str(v) if v is not None else '' for v in values)


def build_events(namespace=None):
    """从平台库内实体实时构建 OpenLineage 事件列表（不依赖外部状态，可重复调用）。"""
    from sqlalchemy import or_

    from myapp.models.model_dataset import Dataset
    from myapp.models.model_dimension import Dimension_table
    from myapp.models.model_etl_pipeline import ETL_Pipeline, ETL_Task
    from myapp.models.model_job import Pipeline as PipelineModel, Task as TaskModel
    from myapp.models.model_metadata import Metadata_table
    from myapp.models.model_metadata_metric import Metadata_metric
    from myapp.models.model_serving import InferenceService
    from myapp.models.model_sqllab_query import Sqllab_Query
    from myapp.models.model_train_model import Training_Model

    namespace = namespace or BLOOD_NAMESPACE
    event_time = _now_iso()
    events = []
    registry = {}   # 规范化小写表名 -> (namespace, 实体注册名)

    def register(namespace_, name):
        if name:
            canonical = _normalize_table_ref(name)
            registry.setdefault(canonical, (namespace_, name))
            registry.setdefault(canonical.split('.')[-1], (namespace_, name))

    def resolve_table(refs):
        resolved = []
        for ref in refs:
            hit = registry.get(ref) or registry.get(ref.split('.')[-1])
            resolved.append(hit if hit else (NS_METADATA, ref))
        return resolved

    # 1) 实体注册（DatasetEvent）：让未挂任务的实体也能被检索/查看详情
    for t in db.session.query(Metadata_table).all():
        name = _table_dataset_name(t.db, t.table)
        if name:
            register(NS_METADATA, name)
            events.append(_dataset_event(event_time, NS_METADATA, name))
    for d in db.session.query(Dimension_table).all():
        name = (d.table_name or '').strip()
        if name:
            register(NS_DIMENSION, name)
            events.append(_dataset_event(event_time, NS_DIMENSION, name))
    metric_rows = db.session.query(Metadata_metric).all()
    for m in metric_rows:
        if m.name:
            events.append(_dataset_event(event_time, NS_METRIC, m.name))
    dataset_rows = db.session.query(Dataset).all()
    for d in dataset_rows:
        if d.name:
            events.append(_dataset_event(event_time, NS_DATASET, d.name))
    model_rows = db.session.query(Training_Model).all()
    for m in model_rows:
        name = _model_dataset_name(m)
        if name:
            events.append(_dataset_event(event_time, NS_MODEL, name))
    inference_rows = db.session.query(InferenceService).all()
    for s in inference_rows:
        if s.name:
            events.append(_dataset_event(event_time, NS_INFERENCE, s.name))

    # 2) 作业规格：job_name -> {'run_id', 'inputs', 'outputs', 'parent'}
    jobs = {}

    def put_job(job_name, run_id, inputs, outputs, parent=None):
        jobs[job_name] = {'run_id': run_id, 'inputs': list(inputs), 'outputs': list(outputs), 'parent': parent}

    # 2.1 SQLLab 查询：SQL 读表 -> sqllab 作业 -> 保存的数据集
    sqllab_saved = {}
    for d in dataset_rows:
        path = (d.path or '')
        m = re.search(r'/sqllab/result/(\d+)\.csv', path)
        if m:
            sqllab_saved.setdefault(int(m.group(1)), []).append(d.name)
    for q in db.session.query(Sqllab_Query).all():
        reads, _ = extract_sql_tables(q.qsql or '')
        inputs = [{'namespace': ns, 'name': name} for ns, name in resolve_table(reads)]
        outputs = [{'namespace': NS_DATASET, 'name': name} for name in sqllab_saved.get(q.id, [])]
        put_job(
            'sqllab.%s' % q.id,
            _stable_run_id(namespace, 'sqllab.%s' % q.id, q.id, _time_key(q.end_time, q.status)),
            inputs, outputs,
        )

    # 2.2 ETL 任务流 / ETL 任务
    etl_task_jobs = {}
    for p in db.session.query(ETL_Pipeline).all():
        tasks = db.session.query(ETL_Task).filter_by(etl_pipeline_id=p.id).all()
        pipeline_run = _stable_run_id(namespace, 'etl_pipeline.%s' % p.id, p.id, _time_key(p.changed_on))
        pipeline_inputs, pipeline_outputs = [], []
        for t in tasks:
            args = _json_dict(t.task_args, 'etl_task id=%s' % t.id)
            reads, writes = task_table_refs(args)
            inputs = [{'namespace': ns, 'name': name} for ns, name in resolve_table(reads)]
            outputs = [{'namespace': ns, 'name': name} for ns, name in resolve_table(writes)]
            job_name = 'etl_task.%s' % t.id
            put_job(
                job_name,
                _stable_run_id(namespace, job_name, t.id, _time_key(p.changed_on)),
                inputs, outputs,
                parent=(namespace, 'etl_pipeline.%s' % p.id, pipeline_run),
            )
            etl_task_jobs[t.id] = job_name
            pipeline_inputs.extend(inputs)
            pipeline_outputs.extend(outputs)
        put_job('etl_pipeline.%s' % p.id, pipeline_run, pipeline_inputs, pipeline_outputs)

    # 2.3 训练任务流 / 任务
    task_jobs = {}
    dataset_names = {d.name: d for d in dataset_rows if d.name}
    model_by_pipeline = {}
    for m in model_rows:
        if m.pipeline_id:
            model_by_pipeline.setdefault(m.pipeline_id, []).append(m)
    pipelines = db.session.query(PipelineModel).filter(or_(PipelineModel.type == None, PipelineModel.type == '')).all()
    for p in pipelines:
        tasks = db.session.query(TaskModel).filter_by(pipeline_id=p.id).all()
        pipeline_run = _stable_run_id(namespace, 'pipeline.%s' % p.id, p.id, _time_key(p.changed_on))
        pipeline_inputs, pipeline_outputs = [], []
        pipeline_models = model_by_pipeline.get(p.id, [])
        for t in tasks:
            args = _json_dict(t.args, 'task id=%s' % t.id)
            template_name = ''
            if t.job_template is not None:
                template_name = t.job_template.name or ''
            inputs, outputs = [], []
            for name in task_dataset_args(args, template_name, dataset_names):
                inputs.append({'namespace': NS_DATASET, 'name': name})
            for m in pipeline_models:
                if (not template_name or template_name == 'model-register') and args.get('--model_name') == m.name:
                    outputs.append({'namespace': NS_MODEL, 'name': _model_dataset_name(m)})
            job_name = 'task.%s' % t.id
            put_job(
                job_name,
                _stable_run_id(namespace, job_name, t.id, _time_key(p.changed_on)),
                inputs, outputs,
                parent=(namespace, 'pipeline.%s' % p.id, pipeline_run),
            )
            task_jobs[t.id] = job_name
            pipeline_inputs.extend(inputs)
            pipeline_outputs.extend(outputs)
        for m in pipeline_models:
            pipeline_outputs.append({'namespace': NS_MODEL, 'name': _model_dataset_name(m)})
        put_job('pipeline.%s' % p.id, pipeline_run, pipeline_inputs, pipeline_outputs)

    # 2.4 指标归属：Metadata_metric.task_id 指向任务 id（ETL 任务/训练任务），口径 SQL 的表为输入
    for m in metric_rows:
        if not m.name:
            continue
        metric_ref = {'namespace': NS_METRIC, 'name': m.name}
        reads, _ = extract_sql_tables(m.caliber or '')
        inputs = [{'namespace': ns, 'name': name} for ns, name in resolve_table(reads)]
        for tid in _parse_id_list(m.task_id):
            job_name = etl_task_jobs.get(tid) or task_jobs.get(tid)
            if job_name:
                jobs[job_name]['outputs'].append(metric_ref)
                jobs[job_name]['inputs'].extend(inputs)

    # 2.5 推理服务部署：模型 -> inference_deploy 作业 -> 推理服务
    for s in inference_rows:
        if not s.name:
            continue
        inputs = []
        model = _match_inference_model(s, model_rows)
        if model is not None:
            inputs.append({'namespace': NS_MODEL, 'name': _model_dataset_name(model)})
        elif s.model_name:
            inferred_name = '%s:%s' % (s.model_name, s.model_version) if s.model_version else s.model_name
            inputs.append({'namespace': NS_MODEL, 'name': inferred_name})
        outputs = [{'namespace': NS_INFERENCE, 'name': s.name}]
        job_name = 'inference_deploy.%s' % s.id
        put_job(
            job_name,
            _stable_run_id(namespace, job_name, s.id, _time_key(s.model_status, s.deploy_time)),
            inputs, outputs,
        )

    for job_name, spec in jobs.items():
        events.extend(_run_events(
            event_time, namespace, job_name, spec['run_id'],
            spec['inputs'], spec['outputs'], parent=spec['parent'],
        ))
    return events


def task_table_refs(args):
    """ETL 任务参数 -> (读表, 写表) 规范化表名列表。

    * 任意含 sql 的键（filterSQL/sql/querySql...）按 SQL 解析读写表；
    * databaseName + tableName（入库模板参数）组成写入目标表（任务 -> 表）；
      出库模板的源表通过 filterSQL 解析为读表。
    """
    reads, writes = [], []
    for key, value in (args or {}).items():
        if not isinstance(value, str):
            continue
        if 'sql' in str(key).lower() and value.strip():
            r, w = extract_sql_tables(value)
            reads.extend(r)
            writes.extend(w)
    table = str(args.get('tableName') or '').strip() if args else ''
    database = str(args.get('databaseName') or '').strip() if args else ''
    if table:
        writes.append(_normalize_table_ref(_table_dataset_name(database, table)))
    return _dedup(reads), _dedup(writes)


def task_dataset_args(args, template_name, dataset_names):
    """训练任务参数 -> 引用的数据集名称列表。

    * dataset（数据导入导出）模板的 --name 是数据集名；
    * 任意模板的 --dataset / --dataset_name / --dataset_id（id 命中时取对应数据集名）视为数据集引用。
    """
    names = []
    if not args:
        return names
    name = str(args.get('--name') or '').strip()
    if template_name == 'dataset' and name in dataset_names:
        names.append(name)
    for key in ('--dataset', '--dataset_name'):
        value = str(args.get(key) or '').strip()
        if value in dataset_names:
            names.append(value)
    dataset_id = str(args.get('--dataset_id') or '').strip()
    if dataset_id.isdigit():
        for ds_name, row in dataset_names.items():
            if str(row.id) == dataset_id:
                names.append(ds_name)
                break
    return _dedup(names)


def _match_inference_model(service, model_rows):
    for m in model_rows:
        if service.model_name == m.name and (not service.model_version or service.model_version == m.version):
            if service.model_path and m.path and service.model_path != m.path:
                continue
            return m
    return None


def emit_lineage_events(events=None, marquez_url=None, timeout=None, namespace=None):
    """逐条上报 OpenLineage 事件到 Marquez ``POST /api/v1/lineage``；任一条失败立即抛错。"""
    events = build_events(namespace) if events is None else events
    base = (marquez_url if marquez_url is not None else conf.get('MARQUEZ_URL', '')).strip().rstrip('/')
    if not base:
        raise BloodBackendError('未配置 MARQUEZ_URL，无法上报血缘事件')
    timeout = float(timeout if timeout is not None else conf.get('MARQUEZ_TIMEOUT', 10))
    for event in events:
        resp = requests.post(base + '/api/v1/lineage', json=event, timeout=timeout)
        if resp.status_code != 200:
            raise BloodBackendError(
                'Marquez 收录血缘事件失败（%s %s）: %s' % (event.get('eventType', ''), event.get('job', {}).get('name', event.get('dataset', {}).get('name', '')),
                                                        resp.status_code),
                status=resp.status_code, body=resp.text[:500],
            )
    return len(events)


# ---------------------------------------------------------------------------
# Marquez 查询客户端（OpenAPI: Marquez 0.50.0 spec/openapi.yml）
# ---------------------------------------------------------------------------

class MarquezClient:
    """Marquez REST 客户端：HTTP 错误/超时/非法响应显式抛 BloodBackendError 或透传 requests 异常。"""

    def __init__(self, base_url=None, timeout=None):
        self.base_url = (base_url if base_url is not None else conf.get('MARQUEZ_URL', '')).strip().rstrip('/')
        if not self.base_url:
            raise BloodBackendError('未配置 MARQUEZ_URL，无法查询血缘后端')
        self.timeout = float(timeout if timeout is not None else conf.get('MARQUEZ_TIMEOUT', 10))

    def _request(self, method, path, params=None, allow_404=False):
        url = self.base_url + path
        resp = requests.request(method, url, params=params, timeout=self.timeout)
        if allow_404 and resp.status_code == 404:
            return None
        if resp.status_code != 200:
            raise BloodBackendError(
                'Marquez %s %s 返回 %s' % (method, path, resp.status_code),
                status=resp.status_code, body=resp.text[:500],
            )
        try:
            return resp.json()
        except ValueError as e:
            raise BloodBackendError('Marquez %s %s 响应不是合法 JSON（%s）' % (method, path, e))

    def lineage(self, node_id, depth=3):
        """GET /api/v1/lineage?nodeId=&depth= -> graph 节点列表（GraphNode: id/type/data/inEdges/outEdges）。"""
        data = self._request('GET', '/api/v1/lineage', params={'nodeId': node_id, 'depth': int(depth)}, allow_404=True)
        if data is None:
            return []
        graph = data.get('graph') if isinstance(data, dict) else None
        if not isinstance(graph, list):
            raise BloodBackendError('Marquez /api/v1/lineage 响应缺少 graph 列表')
        return graph

    def search(self, query, limit=20, filter=None, namespace=None):
        """GET /api/v1/search?q=&limit= -> SearchResult 列表（{type,name,namespace,nodeId,updatedAt}）。"""
        params = {'q': query, 'limit': int(limit)}
        if filter:
            params['filter'] = filter
        if namespace:
            params['namespace'] = namespace
        data = self._request('GET', '/api/v1/search', params=params)
        results = data.get('results') if isinstance(data, dict) else None
        if not isinstance(results, list):
            raise BloodBackendError('Marquez /api/v1/search 响应缺少 results 列表')
        return results

    def get_dataset(self, namespace, name):
        data = self._request(
            'GET', '/api/v1/namespaces/%s/datasets/%s' % (_quote(namespace), _quote(name)), allow_404=True)
        return data

    def get_job(self, namespace, name):
        data = self._request(
            'GET', '/api/v1/namespaces/%s/jobs/%s' % (_quote(namespace), _quote(name)), allow_404=True)
        return data

    def list_datasets(self, namespace, limit=100):
        data = self._request('GET', '/api/v1/namespaces/%s/datasets' % _quote(namespace), params={'limit': int(limit)})
        datasets = data.get('datasets') if isinstance(data, dict) else None
        if not isinstance(datasets, list):
            raise BloodBackendError('Marquez 数据集列表响应缺少 datasets 列表')
        return datasets

    def list_jobs(self, namespace, limit=100):
        data = self._request('GET', '/api/v1/namespaces/%s/jobs' % _quote(namespace), params={'limit': int(limit)})
        jobs = data.get('jobs') if isinstance(data, dict) else None
        if not isinstance(jobs, list):
            raise BloodBackendError('Marquez 作业列表响应缺少 jobs 列表')
        return jobs


def _quote(segment):
    from urllib.parse import quote
    return quote(str(segment), safe='')


# ---------------------------------------------------------------------------
# Marquez 响应 -> 文档 B 节节点结构 / 子图裁剪 / 自动补全
# ---------------------------------------------------------------------------

def parse_node_id(node_id):
    """Marquez nodeId -> (kind, namespace, name)；格式 dataset:<ns>:<name> / job:<ns>:<name>。"""
    if not node_id or ':' not in str(node_id):
        return None
    kind, rest = str(node_id).split(':', 1)
    if kind not in ('dataset', 'job') or ':' not in rest:
        return None
    namespace, name = rest.split(':', 1)
    if not namespace or not name:
        return None
    return kind, namespace, name


def describe_node(kind, namespace, name):
    """(node_type, platform, node_type_zh)。dataset 按命名空间归类，job 按名称前缀归类。"""
    if kind == 'dataset':
        entry = NAMESPACE_TYPES.get(namespace)
        if entry:
            return entry
        return 'dataset', namespace, '数据集'
    for prefix, entry in JOB_PREFIX_TYPES:
        if str(name or '').startswith(prefix):
            return entry
    return 'job', '任务', '任务'


def default_node_type_zh():
    """平台已知节点类型 -> 中文名（图例全量，含当前图中未出现的类型）。"""
    mapping = {}
    for node_type, _platform, zh in NAMESPACE_TYPES.values():
        mapping[node_type] = zh
    for _prefix, (node_type, _platform, zh) in JOB_PREFIX_TYPES:
        mapping[node_type] = zh
    mapping['job'] = '任务'
    mapping['dataset_other'] = '数据集'
    return mapping


def _build_blood_node(node_id, kind, namespace, name, data, upstream, downstream):
    node_type, platform, node_type_zh = describe_node(kind, namespace, name)
    display_name = (data or {}).get('name') or name
    labels = [node_type_zh]
    tags = (data or {}).get('tags') or []
    for tag in (tags if isinstance(tags, list) else []):
        if tag and tag not in labels:
            labels.append(tag)
    style = NODE_TYPE_STYLE.get(node_type, NODE_TYPE_STYLE['job'])
    return {
        'node_id': node_id,
        'name': display_name,
        'platform': platform,
        'node_type': node_type,
        'node_type_zh': node_type_zh,
        'label': labels,
        'upstream': sorted(set(upstream)),
        'downstream': sorted(set(downstream)),
        'color': style['color'],
        'shape': style['shape'],
    }


def marquez_graph_to_blood(graph_nodes):
    """Marquez GraphNode 列表 -> {node_id: 血缘节点}（邻接由 inEdges.origin / outEdges.destination 推导）。"""
    nodes = {}
    for gn in graph_nodes or []:
        node_id = gn.get('id')
        parsed = parse_node_id(node_id)
        if not parsed:
            continue
        kind, namespace, name = parsed
        data = gn.get('data') or {}
        upstream = [e.get('origin') for e in (gn.get('inEdges') or []) if e.get('origin')]
        downstream = [e.get('destination') for e in (gn.get('outEdges') or []) if e.get('destination')]
        nodes[node_id] = _build_blood_node(node_id, kind, namespace, name, data, upstream, downstream)
    return nodes


def merge_blood_graphs(graphs):
    """合并多个 {node_id: node}：节点取并集，邻接取并集（keyword 多命中时取子图并集）。"""
    merged = {}
    for graph in graphs:
        for node_id, node in (graph or {}).items():
            if node_id not in merged:
                merged[node_id] = dict(node)
                merged[node_id]['upstream'] = list(node.get('upstream') or [])
                merged[node_id]['downstream'] = list(node.get('downstream') or [])
            else:
                merged[node_id]['upstream'] = sorted(set(merged[node_id]['upstream']) | set(node.get('upstream') or []))
                merged[node_id]['downstream'] = sorted(set(merged[node_id]['downstream']) | set(node.get('downstream') or []))
    return merged


def prune_blood_graph(nodes, focus_id, depth_up, depth_down):
    """以 focus_id 为中心按 depth_up 上游 / depth_down 下游 BFS 裁剪子图（邻接剪到子图内）。"""
    if focus_id not in (nodes or {}):
        return {}
    depth_up, depth_down = max(int(depth_up), 0), max(int(depth_down), 0)

    def bfs(start, edge_key, depth):
        kept = {start}
        frontier = {start}
        for _ in range(depth):
            next_frontier = set()
            for nid in frontier:
                for neighbor in (nodes.get(nid, {}).get(edge_key) or []):
                    if neighbor in nodes and neighbor not in kept:
                        next_frontier.add(neighbor)
            if not next_frontier:
                break
            kept |= next_frontier
            frontier = next_frontier
        return kept

    keep = bfs(focus_id, 'upstream', depth_up) | bfs(focus_id, 'downstream', depth_down)
    pruned = {}
    for nid in keep:
        node = dict(nodes[nid])
        node['upstream'] = sorted(u for u in (node.get('upstream') or []) if u in keep)
        node['downstream'] = sorted(d for d in (node.get('downstream') or []) if d in keep)
        pruned[nid] = node
    return pruned


def platform_color_map(nodes, type_style=None):
    """平台 -> 颜色（图例）：按节点 platform/node_type 取 NODE_TYPE_STYLE 或静态 type_style。"""
    mapping = {}
    for node in (nodes or {}).values():
        platform = node.get('platform') or ''
        if not platform or platform in mapping:
            continue
        style = (type_style or {}).get(node.get('node_type') or '')
        if style and style.get('color'):
            mapping[platform] = style['color']
        else:
            mapping[platform] = NODE_TYPE_STYLE.get(node.get('node_type') or '', NODE_TYPE_STYLE['job'])['color']
    return mapping


def node_type_zh_map(nodes, static_zh=None):
    mapping = dict(static_zh or {})
    for node in (nodes or {}).values():
        node_type = node.get('node_type') or ''
        if node_type and node_type not in mapping:
            mapping[node_type] = node.get('node_type_zh') or node_type
    return mapping


def build_node_options(nodes, keyword, limit=20):
    """自动补全（文档 B.2）：仅 node_id/name 子串匹配，排序 完全相等 > 起始匹配 > 其他。"""
    keyword = (keyword or '').strip().lower()
    limit = min(max(int(limit), 1), 100)
    if not keyword:
        return {'options': [], 'total': 0}
    ranked = []
    for node_id, node in (nodes or {}).items():
        name = str(node.get('name') or '')
        node_id_l = str(node_id).lower()
        name_l = name.lower()
        if keyword not in node_id_l and keyword not in name_l:
            continue
        if keyword == name_l or keyword == node_id_l:
            rank = 0
        elif name_l.startswith(keyword) or node_id_l.startswith(keyword):
            rank = 1
        else:
            rank = 2
        ranked.append((rank, name_l, node_id, node))
    ranked.sort(key=lambda item: (item[0], item[1], item[2]))
    options = []
    for _rank, _name_l, node_id, node in ranked[:limit]:
        node_type_zh = node.get('node_type_zh') or ''
        options.append({
            'node_id': node_id,
            'name': node.get('name') or '',
            'platform': node.get('platform') or '',
            'node_type': node.get('node_type') or '',
            'node_type_zh': node_type_zh,
            'value': node_id,
            'label': '%s (%s)' % (node.get('name') or '', node_type_zh),
        })
    return {'options': options, 'total': len(ranked)}


def keyword_match_nodes(nodes, keyword):
    """按 keyword 匹配节点（node_id/name/platform/node_type/label 任一子串命中）。"""
    keyword = (keyword or '').strip().lower()
    if not keyword:
        return []
    matched = []
    for node_id, node in (nodes or {}).items():
        label_text = ' '.join(node.get('label') or []) if isinstance(node.get('label'), list) else str(node.get('label') or '')
        haystack = ' '.join([str(node_id), str(node.get('name') or ''), str(node.get('platform') or ''),
                             str(node.get('node_type') or ''), label_text]).lower()
        if keyword in haystack:
            matched.append(node_id)
    return matched


def node_meta(node):
    return {
        'node_id': node.get('node_id', ''),
        'name': node.get('name', ''),
        'platform': node.get('platform', ''),
        'node_type': node.get('node_type', ''),
        'node_type_zh': node.get('node_type_zh', ''),
        'label': node.get('label', []),
    }


def blood_node_for(kind, namespace, name, data=None):
    """由 (kind, namespace, name, data) 构造血缘节点（详情接口/搜索结果与图节点同构）。"""
    node_id = '%s:%s:%s' % (kind, namespace, name)
    return _build_blood_node(node_id, kind, namespace, name, data or {}, [], [])


def blood_node_from_search_result(result):
    """Marquez SearchResult（{type,name,namespace,nodeId}）-> 血缘节点；无效 nodeId 返回 None。"""
    parsed = parse_node_id((result or {}).get('nodeId'))
    if not parsed:
        return None
    kind, namespace, name = parsed
    return _build_blood_node(result.get('nodeId'), kind, namespace, name,
                             {'name': result.get('name') or name}, [], [])


def rank_search_results(results, keyword):
    """Marquez 候选结果 -> 血缘节点列表，按 完全相等 > 起始匹配 > 其他 排序（仅 node_id/name 匹配）。"""
    keyword = (keyword or '').strip().lower()
    ranked = []
    for result in results or []:
        node = blood_node_from_search_result(result)
        if node is None:
            continue
        name_l = str(node.get('name') or '').lower()
        node_id_l = node['node_id'].lower()
        if keyword not in name_l and keyword not in node_id_l:
            continue
        if keyword == name_l or keyword == node_id_l:
            rank = 0
        elif name_l.startswith(keyword) or node_id_l.startswith(keyword):
            rank = 1
        else:
            rank = 2
        ranked.append((rank, name_l, node['node_id'], node))
    ranked.sort(key=lambda item: (item[0], item[1], item[2]))
    return [item[3] for item in ranked]


def dataset_detail_tabs(node, dataset):
    basic = {
        'node_id': node.get('node_id', ''),
        '名称': dataset.get('name', ''),
        '命名空间': dataset.get('namespace', ''),
        '类型': dataset.get('type', ''),
        '物理名': dataset.get('physicalName', ''),
        '描述': dataset.get('description', ''),
        '来源': dataset.get('sourceName', ''),
        '最近更新': dataset.get('updatedAt', ''),
        '最近写入': dataset.get('lastModifiedAt', ''),
    }
    content = [{'groupName': '基本信息', 'groupContent': {'label': '基本信息', 'type': 'map', 'value': basic}}]
    fields = dataset.get('fields') or []
    if fields:
        content.append({
            'groupName': '字段',
            'groupContent': {'label': '字段', 'type': 'map',
                             'value': {f.get('name', ''): f.get('type', '') for f in fields}},
        })
    tags = dataset.get('tags') or []
    if tags:
        content.append({'groupName': '标签', 'groupContent': {'label': '标签', 'type': 'text', 'value': ', '.join(map(str, tags))}})
    return {'tab1': {'detail': content, 'link': []}}


def job_detail_tabs(node, job):
    latest = job.get('latestRun') or {}
    basic = {
        'node_id': node.get('node_id', ''),
        '名称': job.get('name', ''),
        '命名空间': job.get('namespace', ''),
        '类型': job.get('type', ''),
        '描述': job.get('description', ''),
        '最近运行状态': latest.get('state', ''),
        '最近开始': latest.get('startedAt', ''),
        '最近结束': latest.get('endedAt', ''),
        '最近耗时(ms)': latest.get('durationMs', ''),
    }
    content = [{'groupName': '基本信息', 'groupContent': {'label': '基本信息', 'type': 'map', 'value': basic}}]
    inputs = job.get('inputs') or []
    outputs = job.get('outputs') or []
    if inputs:
        content.append({'groupName': '输入数据集', 'groupContent': {
            'label': '输入数据集', 'type': 'map',
            'value': {'%s:%s' % (d.get('namespace', ''), d.get('name', '')): 'input' for d in inputs}}})
    if outputs:
        content.append({'groupName': '输出数据集', 'groupContent': {
            'label': '输出数据集', 'type': 'map',
            'value': {'%s:%s' % (d.get('namespace', ''), d.get('name', '')): 'output' for d in outputs}}})
    return {'tab1': {'detail': content, 'link': []}}


# ---------------------------------------------------------------------------
# 静态 JSON 回退（BLOOD_JSON_PATH）
# ---------------------------------------------------------------------------

def load_static_graph(path):
    """读取 BLOOD_JSON_PATH 静态血缘文件（{nodes, details, node_type_zh, type_style}）。

    文件缺失/不可读/格式错误显式报错（不静默返回空集）。
    """
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    if not isinstance(data, dict) or not isinstance(data.get('nodes'), dict):
        raise ValueError('血缘静态文件格式错误（缺少 nodes 字典）: %s' % path)
    node_type_zh = data.get('node_type_zh') or {}
    nodes = {}
    for node_id, raw in data['nodes'].items():
        node = dict(raw or {})
        node['node_id'] = node.get('node_id') or node_id
        node['name'] = node.get('name') or node_id
        node['platform'] = node.get('platform') or ''
        node['node_type'] = node.get('node_type') or ''
        node['node_type_zh'] = node.get('node_type_zh') or node_type_zh.get(node['node_type'], node['node_type'])
        label = node.get('label')
        if label is None:
            label = []
        elif isinstance(label, str):
            label = [label]
        node['label'] = label
        node['upstream'] = list(node.get('upstream') or [])
        node['downstream'] = list(node.get('downstream') or [])
        style = NODE_TYPE_STYLE.get(node['node_type'], NODE_TYPE_STYLE['job'])
        node.setdefault('color', style['color'])
        node.setdefault('shape', style['shape'])
        nodes[node_id] = node
    return {
        'nodes': nodes,
        'details': data.get('details') or {},
        'node_type_zh': node_type_zh,
        'type_style': data.get('type_style') or {},
    }
