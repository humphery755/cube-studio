# -*- coding: utf-8 -*-
"""ETL × Airflow DAG 工厂 · 纯函数层（零 airflow 依赖）。

输入：平台 /etl_pipeline_modelview/api/airflow/configs 的 JSON 列表；
输出：每个 ETL_Task 一份 DAG spec（一个任务 = 一个 Airflow DAG，任务级 crontab/selfDepend
语义只能在 DAG 级承载）。被 cube_studio_dag_factory.py（Airflow 壳）消费生成真实 DAG。

跳过规则（不虚构执行/不炸整批）：
- task-config 无 command 的任务不生成 DAG（无执行体的 DAG 是假执行）；
- 单条 pipeline 配置非法（dag_json 坏）只跳过该条并记日志，不影响其余。
"""
import json
import logging

MAX_ACTIVE_RUNS_MULTI = 16


def dag_id(pipeline_name, task_name):
    return 'cs-%s-%s' % (pipeline_name, task_name)


def _map_self_depend(value):
    """selfDepend 三态 → (depends_on_past, max_active_runs)"""
    if value == '自依赖':
        return True, 1
    if value == '单实例运行':
        return False, 1
    return False, MAX_ACTIVE_RUNS_MULTI


def build_dag_specs(configs):
    """configs（/airflow/configs JSON 列表）→ DAG spec 列表

    spec 字段：dag_id / schedule(crontab 或 None) / depends_on_past / max_active_runs /
    command / sensors([{external_dag_id}]) / pipeline_id / task_name
    """
    specs = []
    for row in configs or []:
        try:
            dag_json = json.loads(row.get('dag_json') or '{}')
            if not isinstance(dag_json, dict):
                raise ValueError('dag_json 不是对象')
        except (ValueError, TypeError) as e:
            logging.error('etl pipeline %s 配置非法，跳过：%s', row.get('pipeline_name'), e)
            continue

        pipeline_name = row.get('pipeline_name') or ''
        for task_name, node in dag_json.items():
            task_config = node.get('task-config') or {}
            command = (task_config.get('command') or '').strip()
            if not command:
                # 无执行体不生成 DAG（假执行零容忍）；依赖它的下游 sensor 同步跳过
                continue
            depends_on_past, max_active_runs = _map_self_depend(task_config.get('selfDepend', '多实例运行'))
            specs.append({
                'dag_id': dag_id(pipeline_name, task_name),
                'pipeline_id': row.get('pipeline_id'),
                'task_name': task_name,
                'schedule': (task_config.get('crontab') or '').strip() or None,
                'depends_on_past': depends_on_past,
                'max_active_runs': max_active_runs,
                'command': command,
                'sensors': [{'external_dag_id': dag_id(pipeline_name, upstream)}
                            for upstream in node.get('upstream') or []],
            })
    return specs
