"""可视化模型定义（WP-D / DOC-23）：层模板/ DAG 校验 / ONNX 构建导出 + 视图端点。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_model_define.py'
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

import onnx
from flask import g

from myapp import app, conf, db
from myapp.exceptions import MyappException
from myapp.models.model_model_define import MODEL_DEFINE_WORKFLOWS, Model_Define
from myapp.models.model_team import Project
from myapp.utils import model_define_onnx as onnx_util
from myapp.views.view_model_define import (
    Model_Define_ModelView_Api,
    validate_model_define,
    validate_model_define_name,
)

PREFIX = 'modeldefine_test_'


def cnn_dag():
    return {
        'conv1': {'template': 'Conv2d', 'upstream': [],
                  'task-config': {'in_channels': 3, 'out_channels': 8, 'kernel_size': '3,3', 'padding': '1,1'}},
        'relu1': {'template': 'Activation', 'upstream': ['conv1'], 'task-config': {'activation': 'ReLU'}},
        'pool1': {'template': 'MaxPool2d', 'upstream': ['relu1'], 'task-config': {'kernel_size': '2,2', 'stride': '2,2'}},
        'flat': {'template': 'Flatten', 'upstream': ['pool1'], 'task-config': {}},
        'fc': {'template': 'Linear', 'upstream': ['flat'], 'task-config': {'in_features': 2048, 'out_features': 10}},
        'sm': {'template': 'Activation', 'upstream': ['fc'], 'task-config': {'activation': 'Softmax'}},
    }


class TestLayerTemplates(unittest.TestCase):

    def test_eight_engines_have_templates(self):
        self.assertEqual(set(MODEL_DEFINE_WORKFLOWS),
                         {'CNN', 'DNN', 'RNN', 'LSTM', 'GRU', 'Autoencoder', 'Transformer', 'GNN'})
        for workflow in MODEL_DEFINE_WORKFLOWS:
            template = onnx_util.template_list_for_engine(workflow)
            self.assertEqual(template['workflow'], workflow)
            self.assertTrue(template['templte_list'], workflow)
            self.assertEqual(set(template['template_group_order']), set(template['templte_list']))

    def test_engine_specific_layers(self):
        self.assertIn('Conv2d', json.dumps(onnx_util.template_list_for_engine('CNN')))
        self.assertNotIn('Conv2d', json.dumps(onnx_util.template_list_for_engine('DNN')))
        self.assertIn('LSTM', json.dumps(onnx_util.template_list_for_engine('LSTM')))
        self.assertIn('GRU', json.dumps(onnx_util.template_list_for_engine('GRU')))
        self.assertIn('RNN', json.dumps(onnx_util.template_list_for_engine('RNN')))
        self.assertIn('SelfAttention', json.dumps(onnx_util.template_list_for_engine('Transformer')))
        self.assertIn('ConvTranspose2d', json.dumps(onnx_util.template_list_for_engine('Autoencoder')))

    def test_template_layer_carries_param_schema(self):
        template = onnx_util.template_list_for_engine('CNN')
        conv = next(t for group in template['templte_list'].values() for t in group if t['template_name'] == 'Conv2d')
        params = conv['templte_ui_config']['参数']
        self.assertIn('out_channels', params)
        self.assertEqual(params['out_channels']['type'], 'int')
        self.assertEqual(params['out_channels']['require'], 1)

    def test_unsupported_engine_raises(self):
        with self.assertRaises(ValueError):
            onnx_util.template_list_for_engine('ResNet')


class TestValidateDag(unittest.TestCase):

    def test_valid_linear_dag_topological_order(self):
        order, nodes = onnx_util.validate_dag(cnn_dag())
        self.assertEqual(order[0], 'conv1')
        self.assertEqual(order[-1], 'sm')
        self.assertEqual(len(order), len(nodes))

    def test_empty_dag_raises(self):
        with self.assertRaises(ValueError):
            onnx_util.validate_dag({})

    def test_unknown_template_raises(self):
        with self.assertRaises(ValueError):
            onnx_util.validate_dag({'a': {'template': 'MagicLayer', 'upstream': []}})

    def test_missing_upstream_raises(self):
        with self.assertRaises(ValueError):
            onnx_util.validate_dag({'a': {'template': 'Identity', 'upstream': ['ghost']}})

    def test_multiple_inputs_raises(self):
        dag = {'a': {'template': 'Identity', 'upstream': []},
               'b': {'template': 'Identity', 'upstream': ['a']},
               'c': {'template': 'Identity', 'upstream': ['a', 'b']}}
        with self.assertRaises(ValueError) as ctx:
            onnx_util.validate_dag(dag)
        self.assertIn('多个上游', str(ctx.exception))

    def test_multiple_roots_raises(self):
        dag = {'a': {'template': 'Identity', 'upstream': []},
               'b': {'template': 'Identity', 'upstream': []}}
        with self.assertRaises(ValueError) as ctx:
            onnx_util.validate_dag(dag)
        self.assertIn('输入层', str(ctx.exception))

    def test_cycle_raises(self):
        dag = {'a': {'template': 'Identity', 'upstream': ['b']},
               'b': {'template': 'Identity', 'upstream': ['a']}}
        with self.assertRaises(ValueError):
            onnx_util.validate_dag(dag)

    def test_two_outputs_raises(self):
        dag = {'a': {'template': 'Identity', 'upstream': []},
               'b': {'template': 'Identity', 'upstream': ['a']},
               'c': {'template': 'Identity', 'upstream': ['a']}}
        with self.assertRaises(ValueError):
            onnx_util.validate_dag(dag)


class TestOnnxBuild(unittest.TestCase):

    def _build(self, workflow, dag, config):
        return onnx_util.build_onnx_model(workflow, dag, config)

    def test_cnn_build_and_output_shape(self):
        model = self._build('CNN', cnn_dag(), {'input_shape': [1, 3, 32, 32]})
        onnx.checker.check_model(model)
        self.assertEqual(onnx_util.output_shape(model), [1, 10])
        ops = {node.op_type for node in model.graph.node}
        self.assertTrue({'Conv', 'Relu', 'MaxPool', 'Flatten', 'MatMul', 'Softmax'} <= ops)
        data = onnx_util.export_onnx_bytes('CNN', cnn_dag(), {'input_shape': [1, 3, 32, 32]})
        loaded = onnx.load_from_string(data)
        onnx.checker.check_model(loaded)

    def test_batch_norm_gelu_global_pool(self):
        dag = {
            'conv': {'template': 'Conv2d', 'upstream': [],
                     'task-config': {'in_channels': 3, 'out_channels': 8, 'kernel_size': 3, 'padding': 1}},
            'bn': {'template': 'BatchNormalization', 'upstream': ['conv'], 'task-config': {'num_features': 8}},
            'gelu': {'template': 'Activation', 'upstream': ['bn'], 'task-config': {'activation': 'GELU'}},
            'gap': {'template': 'GlobalAveragePool', 'upstream': ['gelu'], 'task-config': {}},
            'flat': {'template': 'Flatten', 'upstream': ['gap'], 'task-config': {}},
            'fc': {'template': 'Linear', 'upstream': ['flat'], 'task-config': {'in_features': 8, 'out_features': 4}},
        }
        model = self._build('CNN', dag, {'input_shape': [1, 3, 32, 32]})
        self.assertEqual(onnx_util.output_shape(model), [1, 4])
        self.assertIn('Erf', {node.op_type for node in model.graph.node})

    def test_lstm_gru_rnn_export(self):
        for template, in_size, hidden in (('LSTM', 16, 8), ('GRU', 16, 8), ('RNN', 16, 8)):
            dag = {
                'cell': {'template': template, 'upstream': [],
                         'task-config': {'input_size': in_size, 'hidden_size': hidden}},
                'reshape': {'template': 'Reshape', 'upstream': ['cell'], 'task-config': {'shape': '0,-1'}},
                'fc': {'template': 'Linear', 'upstream': ['reshape'],
                       'task-config': {'in_features': hidden * 2, 'out_features': 3}},
            }
            model = self._build(template, dag, {'input_shape': [5, 2, in_size]})
            self.assertEqual(onnx_util.output_shape(model), [5, 3], template)

    def test_transformer_self_attention(self):
        dag = {
            'ln': {'template': 'LayerNormalization', 'upstream': [], 'task-config': {'normalized_shape': 32}},
            'attn': {'template': 'SelfAttention', 'upstream': ['ln'],
                     'task-config': {'embed_dim': 32, 'num_heads': 4}},
            'fc': {'template': 'Linear', 'upstream': ['attn'], 'task-config': {'in_features': 32, 'out_features': 2}},
        }
        model = self._build('Transformer', dag, {'input_shape': [1, 6, 32]})
        self.assertEqual(onnx_util.output_shape(model), [1, 6, 2])

    def test_autoencoder_conv_transpose(self):
        dag = {
            'conv': {'template': 'Conv2d', 'upstream': [],
                     'task-config': {'in_channels': 1, 'out_channels': 4, 'kernel_size': 3, 'stride': 2, 'padding': 1}},
            'up': {'template': 'ConvTranspose2d', 'upstream': ['conv'],
                   'task-config': {'in_channels': 4, 'out_channels': 1, 'kernel_size': '2,2', 'stride': '2,2'}},
            'out': {'template': 'Activation', 'upstream': ['up'], 'task-config': {'activation': 'Sigmoid'}},
        }
        model = self._build('Autoencoder', dag, {'input_shape': [1, 1, 28, 28]})
        self.assertEqual(onnx_util.output_shape(model), [1, 1, 28, 28])

    def test_shape_mismatch_raises_explicitly(self):
        dag = {
            'fc1': {'template': 'Linear', 'upstream': [], 'task-config': {'in_features': 32, 'out_features': 16}},
            'fc2': {'template': 'Linear', 'upstream': ['fc1'], 'task-config': {'in_features': 8, 'out_features': 4}},
        }
        with self.assertRaises(Exception):
            self._build('DNN', dag, {'input_shape': [1, 64]})

    def test_self_attention_divisibility_checked(self):
        dag = {'attn': {'template': 'SelfAttention', 'upstream': [],
                        'task-config': {'embed_dim': 30, 'num_heads': 4}}}
        with self.assertRaises(ValueError):
            self._build('Transformer', dag, {'input_shape': [1, 4, 30]})


class TestModelDefineView(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        db.metadata.create_all(bind=db.engine, tables=[Model_Define.__table__])
        cls.project = Project(name=PREFIX + 'proj', describe='model define test', type='org')
        db.session.add(cls.project)
        db.session.commit()

    @classmethod
    def tearDownClass(cls):
        for obj in db.session.query(Model_Define).filter(Model_Define.name.like(PREFIX + '%')).all():
            db.session.delete(obj)
        db.session.delete(cls.project)
        db.session.commit()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._created_ids = []

    def tearDown(self):
        for mid in self._created_ids:
            row = db.session.query(Model_Define).filter_by(id=mid).first()
            if row is not None:
                db.session.delete(row)
        db.session.commit()

    def _create(self, name=None, workflow='CNN', dag=None, config=None):
        row = Model_Define(
            name=name or (PREFIX + 'cnn'), describe='test', project_id=self.project.id,
            workflow=workflow, dag_json=json.dumps(dag if dag is not None else cnn_dag()),
            config=json.dumps(config if config is not None else {'input_shape': [1, 3, 32, 32]}),
            expand='{}')
        validate_model_define(row)
        db.session.add(row)
        db.session.commit()
        self._created_ids.append(row.id)
        return row

    def _admin(self):
        return SimpleNamespace(username='admin', is_admin=lambda: True)

    def test_name_validation(self):
        self.assertEqual(validate_model_define_name('mnist-cnn_1'), 'mnist-cnn_1')
        self.assertEqual(validate_model_define_name(' mnist '), 'mnist')
        for bad in ('Mnist', '1cnn', '中文名', 'cnn model', 'a' * 101, ''):
            with self.assertRaises(MyappException):
                validate_model_define_name(bad)

    def test_duplicate_name_and_invalid_workflow_rejected(self):
        self._create(name=PREFIX + 'dup')
        dup = Model_Define(name=PREFIX + 'dup', describe='', project_id=self.project.id, workflow='CNN')
        with self.assertRaises(MyappException):
            validate_model_define(dup)
        bad_engine = Model_Define(name=PREFIX + 'badengine', describe='', project_id=self.project.id,
                                  workflow='ResNet')
        with self.assertRaises(MyappException):
            validate_model_define(bad_engine)
        bad_json = Model_Define(name=PREFIX + 'badjson', describe='', project_id=self.project.id, workflow='CNN',
                                dag_json='{broken', config='{}')
        with self.assertRaises(MyappException):
            validate_model_define(bad_json)

    def test_template_list_endpoints(self):
        row = self._create(name=PREFIX + 'tpl', workflow='LSTM')
        view = Model_Define_ModelView_Api()
        with app.test_request_context('/model_define_modelview/api/template/list/'):
            default_resp = view.template_list(None)
        self.assertEqual(default_resp.get_json()['workflow'], 'CNN')
        with app.test_request_context('/model_define_modelview/api/template/list/%s' % row.id):
            resp = view.template_list(row.id)
        data = resp.get_json()
        self.assertEqual(data['workflow'], 'LSTM')
        templates = [t for group in data['templte_list'].values() for t in group]
        self.assertTrue(any(t['template_name'] == 'LSTM' for t in templates))
        self.assertTrue(all(t['template_id'] >= 1 for t in templates))

    def test_config_get_and_post_permissions(self):
        row = self._create(name=PREFIX + 'cfg')
        view = Model_Define_ModelView_Api()
        with app.test_request_context('/model_define_modelview/api/config/%s' % row.id):
            data = view.model_define_config(row.id).get_json()
        self.assertEqual(data['status'], 0)
        self.assertIn('conv1', data['dag_json'])
        self.assertEqual(data['workflow'], 'CNN')
        new_dag = {'fc': {'template': 'Linear', 'upstream': [],
                          'task-config': {'in_features': 4, 'out_features': 2}}}
        with app.test_request_context('/model_define_modelview/api/config/%s' % row.id, method='POST',
                                      json={'config': {'input_shape': [1, 4]}, 'dag_json': new_dag}):
            g.user = self._admin()
            saved = view.model_define_config(row.id).get_json()
        self.assertEqual(saved['status'], 0)
        db.session.expire_all()
        refreshed = db.session.query(Model_Define).filter_by(id=row.id).first()
        self.assertEqual(json.loads(refreshed.dag_json), new_dag)
        self.assertEqual(json.loads(refreshed.config), {'input_shape': [1, 4]})

        other_user = SimpleNamespace(username='someone-else', is_admin=lambda: False)
        with app.test_request_context('/model_define_modelview/api/config/%s' % row.id, method='POST',
                                      json={'config': {}}):
            g.user = other_user
            denied = view.model_define_config(row.id).get_json()
        self.assertEqual(denied['status'], -1)

    def test_submit_export_onnx_json(self):
        row = self._create(name=PREFIX + 'export')
        view = Model_Define_ModelView_Api()
        with mock.patch.dict(conf, {'MODEL_DEFINE_EXPORT_DIR': self.tmp.name}):
            with app.test_request_context('/model_define_modelview/api/submit_model_define/%s?format=json' % row.id):
                g.user = self._admin()
                resp = view.submit_model_define(row.id)
        data = resp.get_json()
        self.assertEqual(data['status'], 0, data)
        result = data['result']
        self.assertEqual(result['output_shape'], [1, 10])
        self.assertTrue(os.path.isfile(result['artifact_path']))
        self.assertTrue(result['artifact_path'].startswith(self.tmp.name))
        model = onnx.load(result['artifact_path'])
        onnx.checker.check_model(model)
        self.assertEqual(result['onnx_bytes'], os.path.getsize(result['artifact_path']))
        db.session.expire_all()
        refreshed = db.session.query(Model_Define).filter_by(id=row.id).first()
        self.assertIn(result['sha256'], json.loads(refreshed.expand)['export']['sha256'])

    def test_submit_redirects_without_json_format(self):
        row = self._create(name=PREFIX + 'redir')
        view = Model_Define_ModelView_Api()
        with mock.patch.dict(conf, {'MODEL_DEFINE_EXPORT_DIR': self.tmp.name}):
            with app.test_request_context('/model_define_modelview/api/submit_model_define/%s' % row.id):
                g.user = self._admin()
                resp = view.submit_model_define(row.id)
        self.assertEqual(resp.status_code, 302)
        self.assertIn('/frontend/modelDefine', resp.headers['Location'])

    def test_submit_invalid_dag_returns_status_1(self):
        bad_dag = {'a': {'template': 'Identity', 'upstream': []},
                   'x': {'template': 'Identity', 'upstream': ['y']},
                   'y': {'template': 'Identity', 'upstream': ['x']}}
        row = self._create(name=PREFIX + 'baddag', dag=bad_dag)
        view = Model_Define_ModelView_Api()
        with mock.patch.dict(conf, {'MODEL_DEFINE_EXPORT_DIR': self.tmp.name}):
            with app.test_request_context('/model_define_modelview/api/submit_model_define/%s?format=json' % row.id):
                g.user = self._admin()
                data = view.submit_model_define(row.id).get_json()
        self.assertEqual(data['status'], 1)
        self.assertIn('环', data['message'])

    def test_web_redirect_to_visionplus(self):
        row = self._create(name=PREFIX + 'web')
        view = Model_Define_ModelView_Api()
        with app.test_request_context('/model_define_modelview/api/web/%s' % row.id):
            resp = view.web(row.id)
        self.assertEqual(resp.status_code, 302)
        location = resp.headers['Location']
        self.assertIn('/frontend/showOutLink?url=', location)
        self.assertIn('scenes%3Dmodel_define', location)
        self.assertIn('pipeline_id%%3D%s' % row.id, location)


if __name__ == '__main__':
    unittest.main()
