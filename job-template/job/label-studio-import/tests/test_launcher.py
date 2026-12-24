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
        import contextlib, io
        resp = mock.Mock()
        resp.status_code = 401
        resp.text = 'Invalid token'
        err = io.StringIO()
        with mock.patch.object(self.m.requests, "post", return_value=resp), \
                mock.patch.object(self.m, 'build_tasks_from_file', return_value=[{'data': {}}]), \
                contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as ctx:
                self.m.run_import(self._args())
        self.assertNotEqual(ctx.exception.code, 0)
        self.assertIn('Token 无效', err.getvalue())

    def test_404_project_not_found_exits_nonzero(self):
        import contextlib, io
        resp = mock.Mock()
        resp.status_code = 404
        resp.text = 'Not found'
        err = io.StringIO()
        with mock.patch.object(self.m.requests, "post", return_value=resp), \
                mock.patch.object(self.m, 'build_tasks_from_file', return_value=[{'data': {}}]), \
                contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit):
                self.m.run_import(self._args())
        self.assertIn('项目不存在', err.getvalue())

    def test_connection_error_exits_nonzero(self):
        import contextlib, io
        import requests as _r
        err = io.StringIO()
        with mock.patch.object(self.m.requests, "post", side_effect=_r.ConnectionError("refused")), \
                mock.patch.object(self.m, 'build_tasks_from_file', return_value=[{'data': {}}]), \
                contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit):
                self.m.run_import(self._args())
        self.assertIn('不可达', err.getvalue())


class RunExportTest(unittest.TestCase):
    def setUp(self):
        self.m = load_module()
        self.tmp = tempfile.mkdtemp()
        self.save_path = os.path.join(self.tmp, 'out.json')

    def _args(self, **kw):
        base = dict(label_studio_host='http://ls', token='tok', project_id=1,
                    export_format='JSON', only_annotated='true', save_path=self.save_path)
        base.update(kw)
        return type('Args', (), base)()

    def _formats_resp(self, names=('JSON', 'CSV')):
        resp = mock.Mock()
        resp.status_code = 200
        resp.json.return_value = {'formats': [{'name': n} for n in names]}
        return resp

    def _content_resp(self, content=b'{"x": 1}'):
        resp = mock.Mock()
        resp.status_code = 200
        resp.content = content
        resp.json.return_value = {}
        return resp

    def test_export_formats_validated_then_downloaded(self):
        with mock.patch.object(self.m.requests, 'get',
                               side_effect=[self._formats_resp(), self._content_resp()]) as get:
            self.m.run_export(self._args())
        urls = [c[0][0] for c in get.call_args_list]
        self.assertEqual(urls[0], 'http://ls/api/projects/1/export/formats')
        self.assertIn('exportType=JSON', urls[1])
        self.assertNotIn('download_all_tasks', urls[1])
        with open(self.save_path, 'rb') as f:
            self.assertEqual(f.read(), b'{"x": 1}')

    def test_only_annotated_false_adds_download_all_tasks(self):
        with mock.patch.object(self.m.requests, 'get',
                               side_effect=[self._formats_resp(), self._content_resp()]):
            self.m.run_export(self._args(only_annotated='false'))
        # 校验在 side_effect 序列里拿不到 url，改经 url 断言：重建一遍抓 url
        urls = []
        def fake_get(url, **kw):
            urls.append(url)
            return self._formats_resp() if 'formats' in url else self._content_resp()
        with mock.patch.object(self.m.requests, 'get', side_effect=fake_get):
            self.m.run_export(self._args(only_annotated='false'))
        self.assertIn('download_all_tasks=true', urls[-1])

    def test_format_not_in_available_list_exits_nonzero(self):
        with mock.patch.object(self.m.requests, 'get', return_value=self._formats_resp(('JSON',))):
            with self.assertRaises(SystemExit):
                self.m.run_export(self._args(export_format='YOLO'))

    def test_empty_export_file_exits_nonzero(self):
        with mock.patch.object(self.m.requests, 'get',
                               side_effect=[self._formats_resp(), self._content_resp(b'')]):
            with self.assertRaises(SystemExit):
                self.m.run_export(self._args())


if __name__ == '__main__':
    unittest.main()
