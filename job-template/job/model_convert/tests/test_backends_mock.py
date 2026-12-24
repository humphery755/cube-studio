"""S2 model_convert backends/verify 测试：调用契约（fake 依赖模块注入，宿主机无 torch/onnxruntime）。

运行：cd job-template && PYTHONPATH=job/model_convert ../.venv/bin/python -m unittest discover -s job/model_convert/tests
"""
import shutil
import sys
import tempfile
import types
import unittest
from types import SimpleNamespace
from unittest import mock


def _ctx(**kw):
    base = dict(model_type='torch', model_path='/m/x.pth', export_model_path='/out/x.onnx',
                base='/out/x', arch=None, input_name=None, output_name=None)
    base.update(kw)
    return SimpleNamespace(**base)


class RegistryTest(unittest.TestCase):
    def test_registry_has_first_release_backends(self):
        from backends import BACKENDS
        self.assertEqual(set(BACKENDS), {'onnx', 'quantize', 'openvino', 'engine'})


class QuantizeTest(unittest.TestCase):
    def test_calls_quantize_dynamic_with_qint8_per_channel(self):
        fake_ort = types.ModuleType('onnxruntime')
        fake_quant = types.ModuleType('onnxruntime.quantization')
        fake_quant.quantize_dynamic = mock.Mock()
        fake_quant.QuantType = SimpleNamespace(QInt8='QInt8')
        fake_ort.quantization = fake_quant
        with mock.patch.dict(sys.modules, {'onnxruntime': fake_ort,
                                           'onnxruntime.quantization': fake_quant}):
            from backends import quantize
            outputs = quantize.convert(_ctx())
        fake_quant.quantize_dynamic.assert_called_once()
        kwargs = fake_quant.quantize_dynamic.call_args.kwargs
        self.assertEqual(kwargs.get('weight_type'), 'QInt8')
        self.assertTrue(kwargs.get('per_channel'))
        self.assertEqual(outputs, ['/out/x-int8.onnx'])


class OpenvinoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.ctx = _ctx(export_model_path='%s/x.onnx' % self.tmp, base='%s/x' % self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_invokes_ovc_with_io_paths(self):
        from backends import openvino
        with mock.patch.object(openvino.subprocess, 'run') as m_run:
            m_run.return_value = SimpleNamespace(returncode=0, stdout='', stderr='')
            outputs = openvino.convert(self.ctx)
        cmd = m_run.call_args.args[0]
        self.assertIn('ovc', cmd[0])
        self.assertIn('%s/x.onnx' % self.tmp, cmd)
        self.assertTrue(any('%s/x_openvino' % self.tmp in part for part in cmd), cmd)
        self.assertEqual(outputs, ['%s/x_openvino/model.xml' % self.tmp])

    def test_nonzero_exit_raises(self):
        from backends import openvino
        with mock.patch.object(openvino.subprocess, 'run') as m_run:
            m_run.return_value = SimpleNamespace(returncode=1, stdout='', stderr='boom')
            with self.assertRaisesRegex(RuntimeError, 'openvino'):
                openvino.convert(self.ctx)


class EngineTest(unittest.TestCase):
    def test_builds_fp32_and_fp16_engines(self):
        from backends import engine
        with mock.patch.object(engine.subprocess, 'run') as m_run:
            m_run.return_value = SimpleNamespace(returncode=0, stdout='', stderr='')
            outputs = engine.convert(_ctx())
        self.assertEqual(outputs, ['/out/x-FP32.engine', '/out/x-FP16.engine'])
        cmds = [c.args[0] for c in m_run.call_args_list]
        self.assertEqual(len(cmds), 2)
        for cmd in cmds:
            self.assertIn('trtexec', cmd[0])
            self.assertTrue(any('/out/x.onnx' in part for part in cmd), cmd)
        self.assertTrue(any('--fp16' in cmd for cmd in cmds))


class OnnxExportTest(unittest.TestCase):
    def test_yolo_mode_uses_ultralytics_export_with_fixed_args(self):
        fake_ultra = types.ModuleType('ultralytics')
        exported = mock.Mock()
        exported.export.return_value = '/out/x.onnx'
        fake_ultra.YOLO = mock.Mock(return_value=exported)
        with mock.patch.dict(sys.modules, {'ultralytics': fake_ultra}):
            from backends import onnx_export
            outputs = onnx_export.convert(_ctx(model_type='yolo'))
        fake_ultra.YOLO.assert_called_once_with('/m/x.pth')
        kwargs = exported.export.call_args.kwargs
        self.assertEqual(kwargs.get('format'), 'onnx')
        self.assertEqual(kwargs.get('imgsz'), 640)
        self.assertEqual(kwargs.get('opset'), 12)
        self.assertTrue(kwargs.get('dynamic'))
        self.assertTrue(kwargs.get('simplify'))
        self.assertTrue(kwargs.get('nms'))
        self.assertEqual(outputs, ['/out/x.onnx'])


class VerifyTest(unittest.TestCase):
    def test_close_outputs_pass(self):
        from verify import numeric_check
        numeric_check.assert_close([1.0, 2.0], [1.0001, 2.0002], tol=1e-3)

    def test_diverged_outputs_raise(self):
        from verify import numeric_check
        with self.assertRaisesRegex(ValueError, '数值校验'):
            numeric_check.assert_close([1.0, 2.0], [1.5, 2.0], tol=1e-3)


if __name__ == '__main__':
    unittest.main()
