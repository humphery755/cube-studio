"""S2 model_convert start.py 测试：格式分发/错误隔离/退出码/BASE 推导（纯逻辑，torch 链由 Task 5 填实）。

运行：cd job-template && PYTHONPATH=job/model_convert ../.venv/bin/python -m unittest discover -s job/model_convert/tests
"""
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import start


def _ctx(**kw):
    base = dict(model_type='torch', model_path='/m/x.pth', export_model_path='/out/x.onnx',
                do_quantize=False, onnx2engine=False)
    base.update(kw)
    return SimpleNamespace(**base)


class ParseFormatsTest(unittest.TestCase):
    def test_normalizes_case_space_and_duplicates(self):
        self.assertEqual(start.parse_formats(' OpenVINO , onnx ,openvino'),
                         ['onnx', 'openvino'])

    def test_onnx_auto_added_as_prerequisite(self):
        self.assertEqual(start.parse_formats('openvino'), ['onnx', 'openvino'])

    def test_empty_defaults_to_onnx(self):
        self.assertEqual(start.parse_formats(''), ['onnx'])

    def test_unknown_format_rejected(self):
        with self.assertRaisesRegex(ValueError, 'coreml'):
            start.parse_formats('onnx,coreml')


class DeriveBaseTest(unittest.TestCase):
    def test_strips_onnx_suffix(self):
        self.assertEqual(start.derive_base('/out/x.onnx'), '/out/x')

    def test_no_suffix_unchanged(self):
        self.assertEqual(start.derive_base('/out/x'), '/out/x')

    def test_nested_path_preserved(self):
        self.assertEqual(start.derive_base('/a/b/c/export.onnx'), '/a/b/c/export')


class RunBackendsTest(unittest.TestCase):
    def test_failure_isolated_others_continue(self):
        def ok(ctx):
            return ['/out/x_openvino/model.xml']

        def boom(ctx):
            raise RuntimeError('engine 挂了')

        ok_list, fail_list = start.run_backends(
            ['onnx', 'openvino', 'engine'], _ctx(),
            registry={'onnx': lambda ctx: ['/out/x.onnx'], 'openvino': ok, 'engine': boom})
        self.assertEqual([f for f, _ in ok_list], ['onnx', 'openvino'])
        self.assertEqual([f for f, _ in fail_list], ['engine'])
        self.assertIn('engine 挂了', fail_list[0][1])

    def test_unbuilt_format_fails_explicitly(self):
        ok_list, fail_list = start.run_backends(
            ['onnx', 'ncnn'], _ctx(), registry={'onnx': lambda ctx: ['/out/x.onnx']})
        self.assertEqual([f for f, _ in ok_list], ['onnx'])
        self.assertEqual([f for f, _ in fail_list], ['ncnn'])
        self.assertIn('未构建', fail_list[0][1])


class MainExitCodeTest(unittest.TestCase):
    def test_any_failure_exits_2(self):
        def boom(ctx):
            raise RuntimeError('导出失败')

        code = start.main(
            ['--model_type', 'torch', '--model_path', '/m/x.pth',
             '--export_model_path', '/out/x.onnx', '--export_format', 'onnx'],
            registry={'onnx': boom})
        self.assertEqual(code, 2)

    def test_all_success_exits_0(self):
        code = start.main(
            ['--model_type', 'torch', '--model_path', '/m/x.pth',
             '--export_model_path', '/out/x.onnx', '--export_format', 'onnx'],
            registry={'onnx': lambda ctx: ['/out/x.onnx']})
        self.assertEqual(code, 0)

    def test_onnx2engine_adds_engine_format(self):
        seen = []
        code = start.main(
            ['--model_type', 'torch', '--model_path', '/m/x.pth',
             '--export_model_path', '/out/x.onnx', '--export_format', 'onnx',
             '--onnx2engine', 'true'],
            registry={'onnx': lambda ctx: seen.append('onnx') or ['/out/x.onnx'],
                      'engine': lambda ctx: seen.append('engine') or ['/out/x-FP32.engine']})
        self.assertEqual(code, 0)
        self.assertEqual(seen, ['onnx', 'engine'])


class RegistryLoadTest(unittest.TestCase):
    """I2：backends 导入失败必须显式报错（不静默空表）。"""

    def test_import_error_raises(self):
        with mock.patch.dict(sys.modules, {'backends': None}):
            with self.assertRaisesRegex(RuntimeError, 'backends'):
                start.load_registry()


class TracebackTest(unittest.TestCase):
    """I3：失败清单保留 traceback（可定位文件/行号）。"""

    def test_failure_records_traceback(self):
        def boom(ctx):
            raise RuntimeError('导出失败')

        _ok, fail_list = start.run_backends(['onnx'], _ctx(), registry={'onnx': boom})
        self.assertIn('Traceback', fail_list[0][1])


if __name__ == '__main__':
    unittest.main()
