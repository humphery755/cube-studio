"""WP-J3 任务推荐测试：Pipeline.dag_json 共现统计 + rec_job_template 静态融合排序 + 端点 mixin。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_job_template_recommend.py'
"""
import json
import os
import sys
import unittest
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, db
from myapp.models.model_job import Job_Template, Pipeline
from myapp.models.model_team import Project
from myapp.utils.job_template_recommend import recommend_next
from myapp.views.baseApi import MyappModelRestApi
from myapp.views.job_template_recommend_mixin import JobTemplateRecommendMixin


class RecommendTestBase(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        project = db.session.query(Project.id).order_by(Project.id).first()
        if project is None:
            raise RuntimeError('dev 库缺少 project 数据，无法运行任务推荐测试')
        cls.project_id = project[0]
        cls.pipeline_ids = []
        cls.template_ids = []
        cls.prefix = 'rec-%s-' % uuid.uuid4().hex[:8]

    @classmethod
    def tearDownClass(cls):
        if cls.pipeline_ids:
            db.session.query(Pipeline).filter(Pipeline.id.in_(cls.pipeline_ids)).delete(
                synchronize_session=False)
        if cls.template_ids:
            db.session.query(Job_Template).filter(Job_Template.id.in_(cls.template_ids)).delete(
                synchronize_session=False)
        db.session.commit()

    def _pipeline(self, dag):
        name = self.prefix + 'pipe-' + uuid.uuid4().hex[:6]
        row = Pipeline(name=name, describe='推荐测试', project_id=self.project_id,
                       dag_json=dag if isinstance(dag, str) else json.dumps(dag))
        db.session.add(row)
        db.session.commit()
        self.pipeline_ids.append(row.id)
        return row.id

    def _template(self, name, rec=None):
        expand = {}
        if rec is not None:
            expand['rec_job_template'] = rec
        row = Job_Template(name=name, describe='推荐测试', expand=json.dumps(expand))
        db.session.add(row)
        db.session.commit()
        self.template_ids.append(row.id)
        return row.id


class CooccurrenceTest(RecommendTestBase):

    def test_ranks_downstream_by_cooccurrence_frequency(self):
        a = self.prefix + 'A'
        b = self.prefix + 'B'
        c = self.prefix + 'C'
        d = self.prefix + 'D'
        self._pipeline({a: {'upstream': []}, b: {'upstream': [a]}})
        self._pipeline({a: {'upstream': []}, b: {'upstream': [a]}, d: {'upstream': [b]}})
        self._pipeline({a: {'upstream': []}, c: {'upstream': [a]}})
        result = recommend_next(a, limit=5)
        names = [item['name'] for item in result]
        self.assertEqual(names[:2], [b, c])
        self.assertEqual(result[0]['cooccurrence'], 2)
        self.assertEqual(result[0]['score'], 1.0)
        self.assertEqual(result[0]['static'], False)
        self.assertEqual(result[1]['cooccurrence'], 1)
        self.assertEqual(result[1]['score'], 0.5)
        self.assertNotIn(a, names)
        self.assertEqual(names, [b, c])
        # B 的下游只有 D
        b_result = recommend_next(b, limit=5)
        self.assertEqual([item['name'] for item in b_result], [d])

    def test_limit_and_validation(self):
        a = self.prefix + 'limA'
        b = self.prefix + 'limB'
        c = self.prefix + 'limC'
        self._pipeline({a: {'upstream': []}, b: {'upstream': [a]}})
        self._pipeline({a: {'upstream': []}, c: {'upstream': [a]}})
        self.assertEqual(len(recommend_next(a, limit=1)), 1)
        with self.assertRaises(ValueError):
            recommend_next(a, limit=0)
        with self.assertRaises(ValueError):
            recommend_next(a, limit='bad')
        with self.assertRaises(ValueError):
            recommend_next('')

    def test_unknown_template_returns_empty_list(self):
        self.assertEqual(recommend_next(self.prefix + 'none'), [])

    def test_malformed_dag_json_is_skipped(self):
        self._pipeline('not-json')
        a = self.prefix + 'mA'
        b = self.prefix + 'mB'
        self._pipeline({a: {'upstream': []}, b: {'upstream': [a]}})
        result = recommend_next(a, limit=5)
        self.assertEqual([item['name'] for item in result], [b])


class StaticFusionTest(RecommendTestBase):

    def test_static_rec_without_cooccurrence(self):
        source = self.prefix + 'sA'
        target = self.prefix + 'sTarget'
        self._template(source, rec=target)
        result = recommend_next(source, limit=5)
        self.assertEqual(result, [{'name': target, 'score': 0.5, 'cooccurrence': 0, 'static': True}])

    def test_static_rec_list_supported(self):
        source = self.prefix + 'sList'
        t1 = self.prefix + 'sT1'
        t2 = self.prefix + 'sT2'
        self._template(source, rec=[t1, t2])
        names = [item['name'] for item in recommend_next(source, limit=5)]
        self.assertEqual(set(names), {t1, t2})

    def test_static_boost_fuses_with_cooccurrence(self):
        source = self.prefix + 'fA'
        static_target = self.prefix + 'fS'
        co_target = self.prefix + 'fX'
        self._template(source, rec=static_target)
        self._pipeline({source: {'upstream': []},
                        static_target: {'upstream': [source]},
                        co_target: {'upstream': [source]}})
        result = recommend_next(source, limit=5)
        self.assertEqual(result[0]['name'], static_target)
        self.assertEqual(result[0]['score'], 1.5)
        self.assertTrue(result[0]['static'])
        self.assertEqual(result[0]['cooccurrence'], 1)
        self.assertEqual(result[1]['name'], co_target)
        self.assertEqual(result[1]['score'], 1.0)
        self.assertFalse(result[1]['static'])


class _RecommendView(JobTemplateRecommendMixin, MyappModelRestApi):
    pass


class RecommendEndpointTest(RecommendTestBase):

    def _view(self):
        return object.__new__(_RecommendView)

    def test_decorator_url_registered(self):
        urls = JobTemplateRecommendMixin.recommend_job_template._urls
        self.assertIn(('/recommend/<string:job_template_name>', ['GET']), urls)

    def test_endpoint_returns_ranked_list_and_400_on_bad_limit(self):
        source = self.prefix + 'epA'
        target = self.prefix + 'epS'
        self._template(source, rec=target)
        view = self._view()
        with app.test_request_context('/job_template_modelview/api/recommend/%s?limit=1' % source):
            resp = view.recommend_job_template(source)
            status = resp.status_code
            payload = resp.get_json()
        self.assertEqual(status, 200)
        self.assertEqual(payload['status'], 0)
        self.assertEqual(payload['result'][0]['name'], target)
        with app.test_request_context('/job_template_modelview/api/recommend/%s?limit=0' % source):
            resp = view.recommend_job_template(source)
            self.assertEqual(resp.status_code, 400)
            self.assertEqual(resp.get_json()['status'], 1)


if __name__ == '__main__':
    unittest.main()
