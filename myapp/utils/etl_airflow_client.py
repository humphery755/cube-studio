# -*- coding: utf-8 -*-
"""ETL × Airflow REST 客户端。

被 myapp/views/view_etl_pipeline_airflow.py 调用（该文件贴 1000 行上限，REST 逻辑外置于此）。
对接 Airflow 2.x Stable REST API v1：
- 提交：对 dag_json 全部任务各触发一次 dagRun，共用同一 logical_date——下游 ExternalTaskSensor
  默认等「同 logical_date 的外部 run」，只触发根任务则下游（尤其 schedule=None 的）永远不会跑
- 删除：对 dag_json 全部任务逐个 DELETE DAG（404=远程已删，业务降级继续）
dag_json 节点结构与 visionPlus 保存产物同构：节点 key=任务名，字段 task_id/task-config/upstream。
"""
import json
import os
from datetime import datetime, timezone

import requests

from myapp import conf

TIMEOUT = 30


def _conf_value(key):
    """conf 优先、环境变量回退：config.py 的 AIRFLOW_* 是静态空值（run.sh 的
    .env.local 透传只进进程环境不进 conf），归位 config.py 后可撤。"""
    return (conf.get(key) or os.getenv(key, '')).strip()


def json_dumps(obj):
    return json.dumps(obj, ensure_ascii=False)


def _auth():
    return _conf_value('AIRFLOW_USER') or 'admin', _conf_value('AIRFLOW_PASSWD')


def require_airflow():
    """AIRFLOW_HOST 未配置时显式失败（铁律 11：不静默）"""
    host = _conf_value('AIRFLOW_HOST')
    if not host:
        raise RuntimeError('未配置 AIRFLOW_HOST，请先部署 Airflow 并在配置/env 中设置（见 install/airflow/README.md）')
    return host.rstrip('/')


def dag_id(pipeline_name, task_name):
    # cs- 前缀标识平台产出的 DAG，防与 Airflow 侧手工 DAG 混淆
    return 'cs-%s-%s' % (pipeline_name, task_name)


def _dag_nodes(pipeline):
    if not pipeline.dag_json:
        return {}
    dag_json = json.loads(pipeline.dag_json)
    if not isinstance(dag_json, dict):
        raise ValueError('etl_pipeline %s 的 dag_json 不是对象结构' % pipeline.name)
    return dag_json


def root_task_names(pipeline):
    """根任务 = 无 upstream 的任务（触发首跑只需根 DAG，下游由 ExternalTaskSensor 串联）"""
    nodes = _dag_nodes(pipeline)
    return [name for name, node in nodes.items() if not node.get('upstream')]


def _assert_ok(response, dag_id, allow_404):
    if 200 <= response.status_code < 300:
        return
    if allow_404 and response.status_code == 404:
        return
    raise RuntimeError('Airflow REST 请求失败：dag=%s status=%s body=%s' % (
        dag_id, response.status_code, response.text[:500]))


def submit(pipeline):
    """提交：立即运行整条流水线——全部任务 DAG 各触发一次 dagRun，共用同一 logical_date。

    同一 logical_date 是下游 ExternalTaskSensor 默认串联语义的前提（sensor 等「同 logical_date
    的外部 run」）；只触发根任务时，schedule=None 的下游 DAG 无人触发永不运行（终审 #4）。
    返回 (dag_json_str, redirect_url)——redirect 指向首个根 DAG 的 Airflow 树视图。
    任一触发失败即抛出（快速失败，不吞）。
    """
    host = require_airflow()
    nodes = _dag_nodes(pipeline)
    if not nodes:
        raise RuntimeError('etl_pipeline %s 的 dag_json 无任务节点，无可提交内容' % pipeline.name)

    logical_date = datetime.now(timezone.utc).isoformat()
    for task_name in nodes:
        _id = dag_id(pipeline.name, task_name)
        response = requests.post(
            '%s/api/v1/dags/%s/dagRuns' % (host, _id),
            auth=_auth(),
            json={'logical_date': logical_date},
            timeout=TIMEOUT,
        )
        _assert_ok(response, _id, allow_404=False)

    roots = root_task_names(pipeline)
    first = (roots or list(nodes))[0]
    redirect = '%s/tree?dag_id=%s' % (host, dag_id(pipeline.name, first))
    return pipeline.dag_json, redirect


def dag_runs(pipeline, limit=20):
    """拉取流水线全部任务 DAG 的 dagRuns（D8 运行实例）。

    单 DAG 404 = 未提交过/已删（业务降级跳过）；其余失败抛出。
    返回 list[dict]：task_name/dag_id/dag_run_id/state/start_date/end_date/
    external_trigger/ui_url（Airflow grid 视图外链）。
    """
    host = require_airflow()
    nodes = _dag_nodes(pipeline)
    runs = []
    for task_name in nodes:
        _id = dag_id(pipeline.name, task_name)
        response = requests.get(
            '%s/api/v1/dags/%s/dagRuns?limit=%d&order_by=-start_date' % (host, _id, limit),
            auth=_auth(),
            timeout=TIMEOUT,
        )
        if response.status_code == 404:
            continue
        _assert_ok(response, _id, allow_404=False)
        for run in response.json().get('dag_runs', []):
            runs.append({
                'task_name': task_name,
                'dag_id': _id,
                'dag_run_id': run.get('dag_run_id'),
                'state': run.get('state'),
                'start_date': run.get('start_date'),
                'end_date': run.get('end_date'),
                'external_trigger': run.get('external_trigger'),
                'ui_url': '%s/dags/%s/grid?dag_run_id=%s' % (
                    host, _id, run.get('dag_run_id') or ''),
            })
    return runs


def delete(pipeline):
    """删除：对 dag_json 全部任务逐个 DELETE DAG。

    404 = 远程已删（业务降级，继续删其余）；其余失败抛出，
    中断本地删除链（pre_delete 调用方依赖此行为，不允许本地删了远程残留的半删态）。
    """
    host = require_airflow()
    nodes = _dag_nodes(pipeline)
    for task_name in nodes:
        _id = dag_id(pipeline.name, task_name)
        response = requests.delete(
            '%s/api/v1/dags/%s' % (host, _id),
            auth=_auth(),
            timeout=TIMEOUT,
        )
        _assert_ok(response, _id, allow_404=True)
