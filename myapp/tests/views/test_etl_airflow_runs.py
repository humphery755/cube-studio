"""D8 /runs 端点测试：引擎分流与错误语义。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python -m unittest discover -s myapp/tests/views -p test_etl_airflow_runs.py'
"""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, db
from myapp.models.model_etl_pipeline import ETL_Pipeline
from myapp.models.model_team import Project
from myapp.views import view_etl_pipeline
from myapp.utils import etl_airflow_client as client


class RunsEndpointTest(unittest.TestCase):
    def _create(self, workflow):
        project = db.session.query(Project).first()
        q = ETL_Pipeline(name='d8-runs-check-%s' % workflow, describe='d8',
                         project_id=project.id,
                         workflow=workflow, dag_json='{}', config='{}', expand='[]')
        db.session.add(q)
        db.session.commit()
        return q.id

    def tearDown(self):
        db.session.rollback()
        ids = [r[0] for r in db.session.query(ETL_Pipeline.id).filter(
            ETL_Pipeline.name.startswith('d8-runs-check-')).all()]
        if ids:
            db.session.query(ETL_Pipeline).filter(ETL_Pipeline.id.in_(ids)).delete(synchronize_session=False)
        db.session.commit()

    def test_airflow_engine_returns_client_runs(self):
        qid = self._create('airflow')
        fake = [{'task_name': 't', 'dag_id': 'cs-x-t', 'state': 'success'}]
        with app.test_request_context():
            with mock.patch.object(view_etl_pipeline.etl_airflow_client, 'dag_runs', return_value=fake) as m:
                from flask import g
                g.user = SimpleNamespace(username='admin', id=1, is_admin=lambda: True)
                res = view_etl_pipeline.ETL_Pipeline_ModelView_Api().runs(qid)
        import json as _json
        data = _json.loads(res.get_data(as_text=True)) if hasattr(res, 'get_data') else res
        self.assertEqual(data['err_msg'], '')
        self.assertEqual(data['runs'], fake)
        m.assert_called_once()

    def test_non_airflow_engine_returns_err_msg(self):
        qid = self._create('azkaban')
        with app.test_request_context():
            with mock.patch.object(view_etl_pipeline.etl_airflow_client, 'dag_runs') as m:
                from flask import g
                g.user = SimpleNamespace(username='admin', id=1, is_admin=lambda: True)
                res = view_etl_pipeline.ETL_Pipeline_ModelView_Api().runs(qid)
        import json as _json
        data = _json.loads(res.get_data(as_text=True)) if hasattr(res, 'get_data') else res
        self.assertIn('暂不支持', data['err_msg'])
        m.assert_not_called()

    def test_missing_pipeline_raises(self):
        with app.test_request_context():
            from flask import g
            g.user = SimpleNamespace(username='admin', id=1, is_admin=lambda: True)
            with self.assertRaises(RuntimeError):
                view_etl_pipeline.ETL_Pipeline_ModelView_Api().runs(999999)


class RunsPageTest(unittest.TestCase):
    def _create(self, workflow):
        project = db.session.query(Project).first()
        q = ETL_Pipeline(name='d8-runs-page-%s' % workflow, describe='d8',
                         project_id=project.id,
                         workflow=workflow, dag_json='{}', config='{}', expand='[]')
        db.session.add(q)
        db.session.commit()
        return q.id

    def tearDown(self):
        db.session.rollback()
        ids = [r[0] for r in db.session.query(ETL_Pipeline.id).filter(
            ETL_Pipeline.name.startswith('d8-runs-page-')).all()]
        if ids:
            db.session.query(ETL_Pipeline).filter(ETL_Pipeline.id.in_(ids)).delete(synchronize_session=False)
        db.session.commit()

    def _get_page(self, qid):
        from flask import g
        with app.test_request_context():
            g.user = SimpleNamespace(username='admin', id=1, is_admin=lambda: True)
            return view_etl_pipeline.ETL_Pipeline_ModelView_Api().runs_page(qid)

    def test_runs_page_renders_dag_runs_rows(self):
        qid = self._create('airflow')
        fake = [{'task_name': 'extract', 'dag_id': 'cs-x-extract', 'dag_run_id': 'r1',
                 'state': 'success', 'start_date': '2026-12-24T01:00:00+00:00',
                 'end_date': '2026-12-24T01:01:00+00:00', 'external_trigger': True,
                 'ui_url': 'http://af/dags/cs-x-extract/grid?dag_run_id=r1'}]
        with mock.patch.object(view_etl_pipeline.etl_airflow_client, 'dag_runs', return_value=fake):
            page = self._get_page(qid)
        html = page if isinstance(page, str) else page.get_data(as_text=True)
        self.assertIn('extract', html)
        self.assertIn('success', html)
        self.assertIn('grid?dag_run_id=r1', html)

    def test_runs_page_non_airflow_shows_message(self):
        qid = self._create('azkaban')
        page = self._get_page(qid)
        html = page if isinstance(page, str) else page.get_data(as_text=True)
        self.assertIn('暂不支持', html)

    def test_runs_page_unreachable_shows_error(self):
        qid = self._create('airflow')
        with mock.patch.object(view_etl_pipeline.etl_airflow_client, 'dag_runs',
                               side_effect=RuntimeError('Airflow REST 请求失败：x')):
            page = self._get_page(qid)
        html = page if isinstance(page, str) else page.get_data(as_text=True)
        self.assertIn('Airflow', html)
        self.assertNotIn('<td', html)  # 错误页无数据行

    def test_config_jump_button_contains_runs_entry(self):
        qid = self._create('airflow')
        from flask import g
        with app.test_request_context():
            g.user = SimpleNamespace(username='admin', id=1, is_admin=lambda: True)
            resp = view_etl_pipeline.ETL_Pipeline_ModelView_Api().pipeline_config(qid)
        data = resp if isinstance(resp, dict) else __import__('json').loads(resp.get_data(as_text=True))
        names = [b['name'] for b in data.get('pipeline_jump_button', [])]
        self.assertIn('运行实例', names)

if __name__ == '__main__':
    unittest.main()
