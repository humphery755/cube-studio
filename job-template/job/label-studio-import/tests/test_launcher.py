"""label-studio 算子契约测试：import 模式任务构造与显式错误语义。

运行：cd job-template && PYTHONPATH=job/label-studio-import ../.venv/bin/python -m unittest discover -s job/label-studio-import/tests
"""
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE_PATH = os.path.join(HERE, '..', 'launcher.py')


def load_module():
    spec = importlib.util.spec_from_file_location('ls_launcher', MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write(tmpdir, name, content):
    path = os.path.join(tmpdir, name)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(content)
    return path


class BuildTasksTest(unittest.TestCase):
    def setUp(self):
        self.m = load_module()
        self.tmp = tempfile.mkdtemp()

    def test_jsonl_bare_object_wrapped_in_data(self):
        path = _write(self.tmp, 't.jsonl', '{"text": "a"}\n{"data": {"text": "b"}}\n')
        tasks = self.m.build_tasks_from_file(path, 'JSON')
        self.assertEqual(tasks, [{'data': {'text': 'a'}}, {'data': {'text': 'b'}}])

    def test_csv_header_to_task_data(self):
        path = _write(self.tmp, 't.csv', 'text,label\nhello,x\n')
        tasks = self.m.build_tasks_from_file(path, 'CSV')
        self.assertEqual(tasks, [{'data': {'text': 'hello', 'label': 'x'}}])

    def test_image_list_each_line_image_field(self):
        path = _write(self.tmp, 't.txt', 'http://x/1.jpg\n/mnt/admin/pipeline/2.png\n\n')
        tasks = self.m.build_tasks_from_file(path, 'CSV')  # 图片清单走 CSV/文本形态
        self.assertEqual(tasks, [{'data': {'image': 'http://x/1.jpg'}},
                                 {'data': {'image': '/mnt/admin/pipeline/2.png'}}])

    def test_auto_by_extension(self):
        self.assertEqual(self.m.detect_format('a.jsonl'), 'JSON')
        self.assertEqual(self.m.detect_format('a.csv'), 'CSV')
        self.assertEqual(self.m.detect_format('a.txt'), 'CSV')
        with self.assertRaises(ValueError):
            self.m.detect_format('a.bin')

    def test_bad_json_line_raises_with_line_number(self):
        path = _write(self.tmp, 't.jsonl', '{"text": "a"}\nnot-json\n')
        with self.assertRaises(ValueError) as ctx:
            self.m.build_tasks_from_file(path, 'JSON')
        self.assertIn('2', str(ctx.exception))


class RunImportTest(unittest.TestCase):
    def setUp(self):
        self.m = load_module()
        self.tmp = tempfile.mkdtemp()
        self.csv_path = _write(self.tmp, 't.csv', 'text,label\nhello,x\n')

    def _args(self, **kw):
        base = dict(label_studio_host='http://ls', token='tok', project_id=1,
                    dataset_path=self.csv_path, format='CSV')
        base.update(kw)
        return type('Args', (), base)()

    def test_post_with_token_and_return_task_ids(self):
        resp = mock.Mock()
        resp.status_code = 200
        resp.json.return_value = {'task_ids': [11, 12]}
        with mock.patch.object(self.m.requests, "post", return_value=resp) as post:
            self.m.run_import(self._args())
        url = post.call_args_list[0][0][0]
        headers = post.call_args_list[0][1]['headers']
        self.assertEqual(url, 'http://ls/api/projects/1/import?return_task_ids=true')
        self.assertEqual(headers['Authorization'], 'Token tok')
        self.assertEqual(post.call_args_list[0][1]['json'], [{'data': {'text': 'hello', 'label': 'x'}}])

    def test_missing_task_ids_exits_nonzero(self):
        resp = mock.Mock()
        resp.status_code = 200
        resp.json.return_value = {'task_ids': []}
        with mock.patch.object(self.m.requests, "post", return_value=resp), \
                mock.patch.object(self.m, 'build_tasks_from_file', return_value=[{'data': {}}]):
            with self.assertRaises(SystemExit) as ctx:
                self.m.run_import(self._args())
        self.assertNotEqual(ctx.exception.code, 0)

    def test_401_token_invalid_message(self):
        resp = mock.Mock()
        resp.status_code = 401
        resp.text = 'Invalid token'
        with mock.patch.object(self.m.requests, "post", return_value=resp), \
                mock.patch.object(self.m, 'build_tasks_from_file', return_value=[{'data': {}}]):
            with self.assertRaises(SystemExit) as ctx:
                self.m.run_import(self._args())
        self.assertNotEqual(ctx.exception.code, 0)

    def test_404_project_not_found_exits_nonzero(self):
        resp = mock.Mock()
        resp.status_code = 404
        resp.text = 'Not found'
        with mock.patch.object(self.m.requests, "post", return_value=resp), \
                mock.patch.object(self.m, 'build_tasks_from_file', return_value=[{'data': {}}]):
            with self.assertRaises(SystemExit):
                self.m.run_import(self._args())

    def test_connection_error_exits_nonzero(self):
        import requests as _r
        with mock.patch.object(self.m.requests, "post", side_effect=_r.ConnectionError("refused")), \
                mock.patch.object(self.m, 'build_tasks_from_file', return_value=[{'data': {}}]):
            with self.assertRaises(SystemExit):
                self.m.run_import(self._args())


if __name__ == '__main__':
    unittest.main()
