"""aihub-register / aihub-inference 算子单测（平台接口 mock）。"""
import csv
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

JOB_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if JOB_DIR not in sys.path:
    sys.path.insert(0, JOB_DIR)

import client
import launcher


class _Resp:
    def __init__(self, status_code=200, payload=None, text=''):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text or json.dumps(self._payload)

    def json(self):
        return self._payload


def _write_app_dir(base, name='demo-app'):
    app_dir = os.path.join(base, name)
    os.makedirs(app_dir, exist_ok=True)
    with open(os.path.join(app_dir, 'app.py'), 'w', encoding='utf-8') as f:
        f.write('from cubestudio.aihub.model import Model\nmodel = None\n')
    info = {
        'name': name, 'version': 'v20270101', 'label': '演示', 'describe': '演示应用',
        'field': '机器视觉', 'scenes': '图像分类', 'pic': 'example.jpg',
        'images': 'registry/cube-studio/aihub:demo-app', 'uuid': '%s-v20270101' % name,
        'price': '0', 'hot': '1',
    }
    with open(os.path.join(app_dir, 'info.json'), 'w', encoding='utf-8') as f:
        json.dump(info, f, ensure_ascii=False)
    return app_dir


class RegisterTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='aihub_register_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_load_card_validates_and_merges(self):
        app_dir = _write_app_dir(self.tmp)
        card, name = launcher.load_card(app_dir, {'label': '覆盖后的中文名'})
        self.assertEqual(name, 'demo-app')
        self.assertEqual(card['label'], '覆盖后的中文名')
        self.assertEqual(card['version'], 'v20270101')

    def test_load_card_requires_app_and_info(self):
        empty_dir = os.path.join(self.tmp, 'empty-app')
        os.makedirs(empty_dir)
        with self.assertRaises(ValueError) as ctx:
            launcher.load_card(empty_dir, {})
        self.assertIn('app.py', str(ctx.exception))
        with open(os.path.join(empty_dir, 'app.py'), 'w') as f:
            f.write('')
        with self.assertRaises(ValueError) as ctx:
            launcher.load_card(empty_dir, {})
        self.assertIn('info.json', str(ctx.exception))

    def test_load_card_rejects_name_mismatch(self):
        app_dir = _write_app_dir(self.tmp)
        with self.assertRaises(ValueError):
            launcher.load_card(app_dir, {'name': 'other-name'})

    def test_load_card_rejects_missing_required_field(self):
        app_dir = _write_app_dir(self.tmp)
        info_file = os.path.join(app_dir, 'info.json')
        info = json.load(open(info_file, encoding='utf-8'))
        info.pop('images')
        with open(info_file, 'w', encoding='utf-8') as f:
            json.dump(info, f, ensure_ascii=False)
        with self.assertRaises(ValueError) as ctx:
            launcher.load_card(app_dir, {})
        self.assertIn('images', str(ctx.exception))

    def test_copy_code_dir(self):
        app_dir = _write_app_dir(self.tmp)
        dest = os.path.join(self.tmp, 'aihub_root')
        target = launcher.copy_code_dir(app_dir, dest, 'deep-learning', 'demo-app')
        self.assertTrue(os.path.isfile(os.path.join(target, 'app.py')))
        self.assertTrue(os.path.isfile(os.path.join(target, 'info.json')))

    def test_main_registers_card(self):
        app_dir = _write_app_dir(self.tmp)
        dest = os.path.join(self.tmp, 'aihub_root')
        with mock.patch.object(launcher.requests, 'post',
                               return_value=_Resp(payload={'status': 0, 'result': {'id': 9, 'name': 'demo-app'}})) as post, \
                mock.patch.dict(os.environ, {'HOST': 'http://platform', 'SECRET': 'tok'}):
            code = launcher.main(['--code_dir', app_dir, '--dest_dir', dest, '--label', '新名字'])
        self.assertEqual(code, 0)
        call = post.call_args
        self.assertEqual(call[0][0], 'http://platform/model_market/all/api/register')
        self.assertEqual(call[1]['headers']['Authorization'], 'tok')
        self.assertEqual(call[1]['json']['name'], 'demo-app')
        self.assertEqual(call[1]['json']['label'], '新名字')
        self.assertTrue(os.path.isfile(os.path.join(dest, 'deep-learning', 'demo-app', 'app.py')))

    def test_main_returns_nonzero_on_platform_error(self):
        app_dir = _write_app_dir(self.tmp)
        with mock.patch.object(launcher.requests, 'post', return_value=_Resp(status_code=400, payload={'message': 'bad'})):
            code = launcher.main(['--code_dir', app_dir])
        self.assertEqual(code, 1)


class InferenceClientTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='aihub_client_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.input_csv = os.path.join(self.tmp, 'in.csv')
        with open(self.input_csv, 'w', encoding='utf-8', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=['image', 'id'])
            writer.writeheader()
            writer.writerow({'image': 'a.jpg', 'id': '1'})
            writer.writerow({'image': 'b.jpg', 'id': '2'})

    def test_inference_url_default_and_host(self):
        self.assertEqual(client.inference_url('app1', 'v20270101'),
                         'http://app1.aihub:80/aihub/app1/api/model/app1/version/v20270101/')
        self.assertEqual(client.inference_url('app1', 'v1', host='http://platform:8080'),
                         'http://platform:8080/aihub/app1/api/model/app1/version/v1/')

    def test_run_writes_csv_with_result_column(self):
        output = os.path.join(self.tmp, 'out.csv')
        responses = [_Resp(payload={'status': 0, 'result': [{'text': 'r1'}]}),
                     _Resp(payload={'status': 0, 'result': [{'text': 'r2'}]})]
        with mock.patch.object(client.requests, 'post', side_effect=responses) as post, \
                mock.patch('sys.stdout'):
            client.run(self.input_csv, output, 'http://app1.aihub/aihub/app1/api/model/app1/version/v1/')
        self.assertEqual(post.call_count, 2)
        self.assertEqual(post.call_args[1]['json'], {'image': 'b.jpg', 'id': '2'})
        with open(output, encoding='utf-8', newline='') as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 2)
        self.assertEqual(json.loads(rows[0]['result']), [{'text': 'r1'}])
        self.assertEqual(rows[1]['id'], '2')

    def test_run_jsonl_input_and_output(self):
        input_jsonl = os.path.join(self.tmp, 'in.jsonl')
        output_jsonl = os.path.join(self.tmp, 'out.jsonl')
        with open(input_jsonl, 'w', encoding='utf-8') as f:
            f.write(json.dumps({'prompt': 'hi'}) + '\n')
        with mock.patch.object(client.requests, 'post',
                               return_value=_Resp(payload={'status': 0, 'result': [{'text': 'ok'}]})), \
                mock.patch('sys.stdout'):
            client.run(input_jsonl, output_jsonl, 'http://url/')
        row = json.loads(open(output_jsonl, encoding='utf-8').read().strip())
        self.assertEqual(json.loads(row['result']), [{'text': 'ok'}])

    def test_run_raises_on_http_error(self):
        with mock.patch.object(client.requests, 'post', return_value=_Resp(status_code=500, payload={})), \
                mock.patch('sys.stdout'):
            with self.assertRaises(RuntimeError):
                client.run(self.input_csv, os.path.join(self.tmp, 'o.csv'), 'http://url/')

    def test_run_raises_on_business_error(self):
        with mock.patch.object(client.requests, 'post',
                               return_value=_Resp(payload={'status': 1, 'message': '模型未加载'})), \
                mock.patch('sys.stdout'):
            with self.assertRaises(RuntimeError) as ctx:
                client.run(self.input_csv, os.path.join(self.tmp, 'o.csv'), 'http://url/')
        self.assertIn('模型未加载', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
