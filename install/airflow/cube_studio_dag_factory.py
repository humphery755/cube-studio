# -*- coding: utf-8 -*-
"""cube-studio ETL DAG 工厂（Airflow 侧部署物）。

放到 Airflow 的 dags 目录：解析器周期调用本模块顶层代码，拉取 cube-studio 平台的
/etl_pipeline_modelview/api/airflow/configs，为每个 ETL_Task 生成一个 DAG（cs- 前缀）。

环境变量：
- CUBE_STUDIO_API：平台地址（如 http://host:8080），必填
- CUBE_STUDIO_API_USER / CUBE_STUDIO_API_PWD：平台登录态（configs 接口需登录）

容错边界（Airflow 侧组件对外部依赖的业务降级）：平台不可达时本模块产出空集并记日志，
不抛异常——已注册 DAG 维持上次状态，平台恢复后自动跟上；这与平台自身的快速失败铁律分属两个组件。
"""
import logging
import os

import requests
from airflow import DAG
from airflow.operators.bash import BashOperator
from airflow.sensors.external_task import ExternalTaskSensor
from datetime import datetime, timedelta

from dag_spec import build_dag_specs

FETCH_TIMEOUT = 15


def fetch_configs():
    """拉取平台 ETL 配置；平台不可达/超时/5xx 属外部依赖的业务降级（空集+日志），不上抛。"""
    base = (os.getenv('CUBE_STUDIO_API') or '').rstrip('/')
    if not base:
        logging.error('cube_studio_dag_factory: 未设置 CUBE_STUDIO_API，不生成任何 DAG')
        return []
    try:
        return _fetch_configs(base)
    except requests.RequestException as exc:
        logging.error('cube_studio_dag_factory: 平台不可达，本轮不生成 DAG: %s', exc)
        return []


def _fetch_configs(base):
    # configs 是 FAB 登录态（session）接口：Basic 头会被 JWT 层拒 422，须 form 登录拿 cookie
    session = requests.Session()
    login = session.post(
        '%s/login/' % base,
        data={'username': os.getenv('CUBE_STUDIO_API_USER', ''),
              'password': os.getenv('CUBE_STUDIO_API_PWD', '')},
        timeout=FETCH_TIMEOUT,
        allow_redirects=False,
    )
    if login.status_code not in (301, 302):
        logging.error('cube_studio_dag_factory: 平台登录失败 status=%s body=%s',
                      login.status_code, login.text[:200])
        return []
    response = session.get(
        '%s/etl_pipeline_modelview/api/airflow/configs' % base,
        timeout=FETCH_TIMEOUT,
    )
    response.raise_for_status()
    return response.json()


DEFAULT_ARGS = {
    'owner': 'cube-studio',
    'retries': 1,
    'retry_delay': timedelta(minutes=5),
}


for spec in build_dag_specs(fetch_configs()):
    dag = DAG(
        dag_id=spec['dag_id'],
        schedule=spec['schedule'],
        start_date=datetime(2024, 1, 1),
        max_active_runs=spec['max_active_runs'],
        default_args={**DEFAULT_ARGS, 'depends_on_past': spec['depends_on_past']},
        tags=['cube-studio', 'etl'],
    )
    run = BashOperator(task_id='run', bash_command=spec['command'], dag=dag)
    for index, sensor in enumerate(spec['sensors']):
        ExternalTaskSensor(
            task_id='wait_%d' % index,
            external_dag_id=sensor['external_dag_id'],
            external_task_id=None,
            timeout=timedelta(hours=6).total_seconds(),
            mode='reschedule',
            dag=dag,
        ) >> run
    globals()[spec['dag_id']] = dag
