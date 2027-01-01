"""AIHub Model 基类：Field/Validator/Field_type、info.json、check_has_load 与 run() 子命令分发。"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from cubestudio.aihub.model import Field, Field_type, Model, Validator, check_has_load


class _DemoModel(Model):
    name = 'demo'
    label = '演示模型'
    describe = '演示描述'
    field = '机器视觉'
    scenes = '图像分类'
    version = 'v20270101'
    images = 'registry/demo:1'
    train_inputs = [Field(Field_type.text, name='--epochs', label='轮数', default='2')]
    inference_inputs = [Field(Field_type.text, name='text', label='文本', required=True)]
    inference_outputs = ['text']

    def set_dataset(self, save_dataset_dir=None):
        self.dataset_dir = save_dataset_dir

    def train(self, save_model_dir=None, epochs=1):
        self.trained = (save_model_dir, epochs)

    def load_model(self, save_model_dir=None, **kwargs):
        self.model = 'loaded'

    def inference(self, text, **kwargs):
        return [{'text': 'echo:' + str(text)}]


class FieldTest(unittest.TestCase):

    def test_field_types(self):
        for name in ('text', 'image', 'audio', 'video', 'file', 'number', 'markdown', 'html', 'select'):
            self.assertTrue(hasattr(Field_type, name))

    def test_field_defaults_and_dict_round_trip(self):
        field = Field(Field_type.image, name='image', label='图片', default='a.jpg', required=True)
        data = field.to_dict()
        self.assertEqual(data['name'], 'image')
        self.assertEqual(data['type'], 'image')
        self.assertEqual(data['require'], 1)
        restored = Field.from_dict(data)
        self.assertEqual(restored.name, 'image')
        self.assertTrue(restored.validators.required)

    def test_field_requires_name(self):
        with self.assertRaises(ValueError):
            Field(Field_type.text)

    def test_validator_rules(self):
        self.assertEqual(Validator().validate('x', ''), '')
        with self.assertRaises(ValueError):
            Validator(required=True).validate('x', '')
        with self.assertRaises(ValueError):
            Validator(pattern=r'^\d+$').validate('x', 'abc')
        with self.assertRaises(ValueError):
            Validator(min_value=1, max_value=5).validate('x', '9')
        with self.assertRaises(ValueError):
            Validator(max_value=5).validate('x', 'not-number')
        with self.assertRaises(ValueError):
            Validator(choices=['a', 'b']).validate('x', 'c')
        self.assertEqual(Validator(min_value=1, max_value=5).validate('x', '3'), '3')

    def test_field_template_schema(self):
        schema = Field(Field_type.image, name='image', label='图片', required=True).to_template_schema()
        self.assertEqual(schema['require'], 1)
        self.assertEqual(schema['type'], 'str')
        self.assertEqual(schema['label'], '图片')


class InfoTest(unittest.TestCase):

    def test_info_card_structure(self):
        info = _DemoModel().info()
        for key in ('name', 'label', 'describe', 'field', 'scenes', 'type', 'status', 'version', 'uuid',
                    'pic', 'hot', 'price', 'images', 'dataset', 'notebook', 'train', 'inference',
                    'pre_train_model', 'service', 'source'):
            self.assertIn(key, info, key)
        self.assertEqual(info['uuid'], 'demo-v20270101')
        self.assertEqual(info['inference']['inputs'][0]['name'], 'text')
        self.assertEqual(info['train']['inputs'][0]['name'], '--epochs')
        self.assertEqual(info['inference']['resource_cpu'], '2')

    def test_write_info(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'info.json')
            _DemoModel().write_info(path)
            data = json.load(open(path, encoding='utf-8'))
            self.assertEqual(data['name'], 'demo')


class CheckHasLoadTest(unittest.TestCase):

    def test_load_model_runs_once(self):
        calls = []

        class _M:
            has_load = False

            @check_has_load
            def load_model(self):
                calls.append(1)

        m = _M()
        m.load_model()
        m.load_model()
        self.assertEqual(len(calls), 1)
        self.assertTrue(m.has_load)


class ValidateInputsTest(unittest.TestCase):

    def test_fills_default_and_checks_required(self):
        model = _DemoModel()
        fields = [Field(Field_type.text, name='prompt', default='hi'),
                  Field(Field_type.text, name='text', required=True)]
        params = model.validate_inputs(fields, {'text': 't', 'extra': 1})
        self.assertEqual(params, {'prompt': 'hi', 'text': 't', 'extra': 1})
        with self.assertRaises(ValueError):
            model.validate_inputs(fields, {'text': ''})

    def test_non_dict_raises(self):
        with self.assertRaises(ValueError):
            _DemoModel().validate_inputs([], ['x'])


class RunCliTest(unittest.TestCase):

    def test_unknown_subcommand_raises(self):
        with mock.patch.object(sys, 'argv', ['app.py', 'bogus']):
            with self.assertRaises(ValueError):
                _DemoModel().run()

    def test_dataset_subcommand(self):
        model = _DemoModel()
        with mock.patch.object(sys, 'argv', ['app.py', 'dataset', '--save_dataset_dir', '/tmp/ds']), \
                mock.patch.object(model, 'write_info'):
            model.run()
        self.assertEqual(model.dataset_dir, '/tmp/ds')

    def test_train_subcommand(self):
        model = _DemoModel()
        with mock.patch.object(sys, 'argv', ['app.py', 'train', '--save_model_dir', '/tmp/m', '--epochs', '5']), \
                mock.patch.object(model, 'write_info'):
            model.run()
        self.assertEqual(model.trained, ('/tmp/m', '5'))

    def test_inference_subcommand(self):
        model = _DemoModel()
        with mock.patch.object(sys, 'argv', ['app.py', 'inference', '--text', 'hello']), \
                mock.patch('sys.stdout'):
            result = model.run()
        self.assertEqual(result, [{'text': 'echo:hello'}])
        self.assertEqual(model.model, 'loaded')

    def test_info_subcommand(self):
        model = _DemoModel()
        with mock.patch.object(sys, 'argv', ['app.py', 'info']), \
                mock.patch.object(model, 'write_info', return_value='/tmp/info.json'), \
                mock.patch('sys.stdout'):
            self.assertEqual(model.run(), '/tmp/info.json')

    def test_base_class_methods_raise(self):
        base = Model()
        with self.assertRaises(NotImplementedError):
            base.set_dataset()
        with self.assertRaises(NotImplementedError):
            base.train()
        with self.assertRaises(NotImplementedError):
            base.load_model()
        with self.assertRaises(NotImplementedError):
            base.inference()
        with self.assertRaises(NotImplementedError):
            base.labelstudio_predict(tasks=[])
        with self.assertRaises(NotImplementedError):
            base.rtsp_inference(None)
        self.assertEqual(base.labelstudio_health(), {})
        self.assertEqual(base.labelstudio_setup(access_token='t', hostname='h'), {})
        self.assertEqual(base.labelstudio_config, {'access_token': 't', 'hostname': 'h'})


class PretrainedSourceTest(unittest.TestCase):

    def test_unknown_source_raises(self):
        from cubestudio.aihub import pretrained
        with self.assertRaises(ValueError):
            pretrained.download_snapshot('x', source='ftp')

    def test_missing_model_id_raises(self):
        from cubestudio.aihub import pretrained
        with self.assertRaises(ValueError):
            pretrained.download_snapshot('')

    def test_missing_hub_library_raises_explicit(self):
        from cubestudio.aihub import pretrained
        with mock.patch.dict(sys.modules, {'modelscope': None, 'modelscope.hub': None,
                                           'modelscope.hub.snapshot_download': None}):
            with self.assertRaises(RuntimeError) as ctx:
                pretrained.download_snapshot('qwen/Qwen2-7B', source='modelscope')
            self.assertIn('modelscope', str(ctx.exception))

    def test_download_uses_modelscope_snapshot_download(self):
        from cubestudio.aihub import pretrained
        fake_module = mock.Mock()
        fake_module.snapshot_download.return_value = '/cache/qwen'
        with mock.patch.dict(sys.modules, {'modelscope.hub.snapshot_download': fake_module}):
            path = pretrained.download_snapshot('qwen/Qwen2-7B', source='modelscope', revision='v1')
        self.assertEqual(path, '/cache/qwen')
        fake_module.snapshot_download.assert_called_once_with('qwen/Qwen2-7B', revision='v1', cache_dir=None, local_dir=None)


if __name__ == '__main__':
    unittest.main()
