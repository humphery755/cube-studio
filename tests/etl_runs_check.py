"""D8 ETL 运行实例集成验收：真实 Airflow dagRuns 往返。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/etl_runs_check.py'
"""
import json
import os
import sys
import time
import traceback

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, db, conf
from myapp.models.model_etl_pipeline import ETL_Pipeline
from myapp.models.model_team import Project
from myapp.utils import etl_airflow_client as client

HOST = (conf.get('AIRFLOW_HOST') or os.getenv('AIRFLOW_HOST', '')).strip().rstrip('/')
USER = conf.get('AIRFLOW_USER') or os.getenv('AIRFLOW_USER', 'admin')
PASSWD = conf.get('AIRFLOW_PASSWD') or os.getenv('AIRFLOW_PASSWD', '')

NAME = 'd8-integration-%d' % time.time()
# 节点走 shell 算子协议（task-config.command 是 Airflow 侧唯一执行体；
# 模板算子无 command 不生成 DAG——工厂的假执行零容忍判据）
DAG_JSON = json.dumps({
    'extract': {'task_id': '1', 'upstream': [], 'task-config': {
        'command': 'echo d8-extract-ok', 'crontab': '', 'selfDepend': '多实例运行'}},
    'load': {'task_id': '2', 'upstream': ['extract'], 'task-config': {
        'command': 'echo d8-load-ok', 'crontab': '', 'selfDepend': '多实例运行'}},
}, ensure_ascii=False)

results = []


def check(name, fn):
    try:
        fn()
        results.append((name, 'PASS', ''))
    except AssertionError as e:
        results.append((name, 'FAIL', str(e)))
    except Exception:
        results.append((name, 'ERROR', traceback.format_exc()))


def _cleanup():
    db.session.rollback()
    q = db.session.query(ETL_Pipeline).filter_by(name=NAME).first()
    if q:
        try:
            client.delete(q)
        except Exception as e:
            print('  清理警告: %s' % e)
        db.session.delete(q)
        db.session.commit()


def scenario_runs_lifecycle():
    """建 airflow 流水线 → 工厂生成 DAG → 提交 → dagRuns → runs API 与页面双验证 → 清理"""
    project = db.session.query(Project).first()
    q = ETL_Pipeline(name=NAME, describe='d8 集成验收', project_id=project.id,
                     workflow='airflow', dag_json=DAG_JSON, config='{}', expand='[]')
    db.session.add(q)
    db.session.commit()
    qid = q.id
    try:
        # 工厂文件周期拉取平台 /airflow/configs 生成 DAG
        dag_id = client.dag_id(NAME, 'extract')
        deadline = time.time() + 90
        exists = False
        while time.time() < deadline:
            r = requests.get('%s/api/v1/dags/%s' % (HOST, dag_id), auth=(USER, PASSWD), timeout=15)
            if r.status_code == 200:
                exists = True
                break
            time.sleep(5)
        assert exists, 'DAG %s 未在 90s 内出现（工厂拉取未生效）' % dag_id

        client.submit(q)
        # 全任务 DAG 共用同一 logical_date 触发后，下游 ExternalTaskSensor 串联执行：
        # 等两任务都到终态且 load=success（下游串联实证，终审 #4——sensor 等同 logical_date 的上游 run）
        terminal = {}
        deadline = time.time() + 420  # ExternalTaskSensor 默认 poke_interval=300s，窗口须覆盖一个完整间隔
        while time.time() < deadline:
            runs = client.dag_runs(q)
            terminal = {r['task_name']: r['state'] for r in runs}
            if len(terminal) >= 2 and set(terminal.values()) <= {'success', 'failed'}:
                break
            time.sleep(5)
        assert 'extract' in terminal and 'load' in terminal, '任务未全部出现 dagRun: %s' % terminal
        assert terminal['extract'] == 'success', '根任务未成功: %s' % terminal
        assert terminal['load'] == 'success', '下游未串联成功（sensor 逻辑日期对齐失败）: %s' % terminal
        first = runs[0]
        for field in ('task_name', 'dag_id', 'state', 'start_date', 'external_trigger', 'ui_url'):
            assert field in first, '字段缺失: %s' % field
        assert first['ui_url'].startswith(HOST)
        print('  dagRuns=%d, 终态: %s' % (len(runs), terminal))

        # runs 端点与页面（登录态）
        from types import SimpleNamespace
        with app.test_request_context():
            from flask import g
            g.user = SimpleNamespace(username='admin', id=1, is_admin=lambda: True)
            from myapp.views.view_etl_pipeline import ETL_Pipeline_ModelView_Api
            res = ETL_Pipeline_ModelView_Api().runs(qid)
            page = ETL_Pipeline_ModelView_Api().runs_page(qid)
        assert res['err_msg'] == '' and res['runs'], res
        html = page if isinstance(page, str) else page.get_data(as_text=True)
        assert first['task_name'] in html and 'Airflow UI' in html, html[:300]
        print('  runs 端点 %d 条；页面含任务行与外链' % len(res['runs']))
    finally:
        _cleanup()


def main():
    assert HOST, 'AIRFLOW_HOST 未配置'
    check('运行实例生命周期: 建流水线→DAG 出现→提交→dagRuns→API+页面→清理', scenario_runs_lifecycle)
    print()
    failed = sum(1 for _, s, _ in results if s != 'PASS')
    for name, status, detail in results:
        print('%s  %s' % (status, name))
        if detail and status != 'PASS':
            print(detail)
    print()
    print('结果: %d 通过 / %d 失败' % (len(results) - failed, failed))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
