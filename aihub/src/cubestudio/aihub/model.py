"""AIHub 应用基类：Model 描述模型基础信息与训练/推理/示例数据/自动化标注/流推理能力。

应用目录下的 app.py 继承 Model 并 `model = Xxx_Model()`；`model.run()` 按命令行子命令分发：
    python app.py [web] [--save_model_dir xx]   # 启动 FastAPI + Gradio（默认子命令）
    python app.py train --arg1 xx               # 调用 train(...)
    python app.py dataset --save_dataset_dir xx # 调用 set_dataset(...)
    python app.py inference --image xx          # load_model + inference 并打印 JSON
    python app.py info                          # 生成 info.json（注册到模型市场的卡片）
"""
import argparse
import functools
import inspect
import json
import os
import sys

import numpy as np


class Field_type:
    text = 'text'
    markdown = 'markdown'
    html = 'html'
    image = 'image'
    audio = 'audio'
    video = 'video'
    file = 'file'
    number = 'number'
    select = 'select'
    json = 'json'


class Validator:
    """参数校验：必填、正则、数值范围、可选值集合。"""

    def __init__(self, required=False, pattern=None, min_value=None, max_value=None,
                 choices=None, message=''):
        self.required = required
        self.pattern = pattern
        self.min_value = min_value
        self.max_value = max_value
        self.choices = choices
        self.message = message

    def validate(self, name, value):
        import re
        empty = value is None or (isinstance(value, str) and not value.strip())
        if empty:
            if self.required:
                raise ValueError(self.message or '参数 %s 必填' % name)
            return value
        if self.choices and value not in self.choices:
            raise ValueError(self.message or '参数 %s 只允许取值 %s' % (name, self.choices))
        if self.pattern and isinstance(value, str) and not re.match(self.pattern, value):
            raise ValueError(self.message or '参数 %s 格式不合法' % name)
        if self.min_value is not None or self.max_value is not None:
            try:
                numeric = float(value)
            except (TypeError, ValueError):
                raise ValueError(self.message or '参数 %s 必须为数值' % name)
            if self.min_value is not None and numeric < float(self.min_value):
                raise ValueError(self.message or '参数 %s 不能小于 %s' % (name, self.min_value))
            if self.max_value is not None and numeric > float(self.max_value):
                raise ValueError(self.message or '参数 %s 不能大于 %s' % (name, self.max_value))
        return value

    def to_dict(self):
        return {
            'required': self.required, 'pattern': self.pattern,
            'min_value': self.min_value, 'max_value': self.max_value,
            'choices': self.choices, 'message': self.message,
        }

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        return cls(required=data.get('required', False), pattern=data.get('pattern'),
                   min_value=data.get('min_value'), max_value=data.get('max_value'),
                   choices=data.get('choices'), message=data.get('message', ''))


class Field:
    """推理/训练输入项描述（名称、类型、中文标签、默认值、校验器）。"""

    def __init__(self, type=Field_type.text, name='', label='', describe='', default='',
                 validators=None, choices=None, required=False):
        if not name:
            raise ValueError('Field 缺少 name')
        self.type = type
        self.name = name
        self.label = label or name
        self.describe = describe or label or name
        self.default = default
        self.choices = choices
        self.validators = validators or Validator(required=required, choices=choices)

    def validate(self, value):
        return self.validators.validate(self.name, value)

    def to_dict(self):
        data = {
            'name': self.name, 'type': self.type, 'label': self.label,
            'describe': self.describe, 'default': self.default,
            'require': 1 if self.validators.required else 0,
            'choices': self.choices or [],
        }
        return data

    def to_template_schema(self):
        """转成任务模板 args 的单个参数 schema（类型为 str/text/number）。"""
        field_type = self.type if self.type in ('text', 'number') else 'str'
        return {
            'type': field_type,
            'item_type': 'str',
            'label': self.label,
            'require': 1 if self.validators.required else 0,
            'choice': self.choices or [],
            'range': '',
            'default': '' if self.default is None else str(self.default),
            'placeholder': '',
            'describe': self.describe,
            'editable': 1,
        }

    @classmethod
    def from_dict(cls, data):
        return cls(type=data.get('type', Field_type.text), name=data.get('name', ''),
                   label=data.get('label', ''), describe=data.get('describe', ''),
                   default=data.get('default', ''), choices=data.get('choices') or None,
                   required=bool(data.get('require') or data.get('required')))


def check_has_load(func):
    """加载模型只执行一次：首次调用后置 has_load=True，后续调用跳过。"""
    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        if getattr(self, 'has_load', False):
            return None
        result = func(self, *args, **kwargs)
        self.has_load = True
        return result
    return wrapper


class Model:
    """AIHub 应用基类：子类声明基础信息与 Field 列表并实现训练/推理方法。"""

    name = ''
    label = ''
    describe = ''
    field = ''
    scenes = ''
    status = 'online'
    version = 'v1'
    pic = 'example.jpg'
    images = ''
    doc = ''
    source = 'github'
    type_ = 'dateset,notebook,train,inference,web'
    hot = 1
    price = 0

    train_inputs = []
    inference_inputs = []
    inference_outputs = ['text']
    web_examples = []
    inference_resource = {'resource_memory': '2G', 'resource_cpu': '2', 'resource_gpu': '0'}
    has_load = False
    model = None
    labelstudio_config = None

    # ---- 能力接口（子类按需实现） ----
    def set_dataset(self, **kwargs):
        raise NotImplementedError('应用未实现 set_dataset（示例数据集下载/生成）')

    def train(self, save_model_dir=None, **kwargs):
        raise NotImplementedError('应用未实现 train')

    def load_model(self, save_model_dir=None, **kwargs):
        raise NotImplementedError('应用未实现 load_model')

    def inference(self, **kwargs):
        raise NotImplementedError('应用未实现 inference')

    def labelstudio_health(self, **kwargs):
        return {}

    def labelstudio_setup(self, **kwargs):
        self.labelstudio_config = {key: kwargs.get(key) for key in ('access_token', 'hostname', 'project')
                                   if key in kwargs}
        return {}

    def labelstudio_predict(self, tasks, project=None, label_config=None, force_reload=False,
                            try_fetch=True, params=None, model_version=None, **kwargs):
        raise NotImplementedError('应用未实现 labelstudio_predict（自动化标注）')

    def rtsp_inference(self, img: np.ndarray, **kwargs) -> np.ndarray:
        raise NotImplementedError('应用未实现 rtsp_inference（流推理）')

    # ---- 输入校验 ----
    def validate_inputs(self, fields, params):
        """按 Field 列表校验并补默认值；未知参数原样透传（供 inference **kwargs 使用）。"""
        if not isinstance(params, dict):
            raise ValueError('推理参数必须是 JSON 对象')
        result = {}
        known = {field.name for field in fields}
        for field in fields:
            value = params.get(field.name, field.default)
            result[field.name] = field.validate(value)
        for key, value in params.items():
            if key not in known:
                result[key] = value
        return result

    # ---- 模型市场卡片 / info.json ----
    def _resource_dict(self):
        resource = self.inference_resource
        if isinstance(resource, dict):
            data = dict(resource)
        else:
            data = {key: getattr(resource, key) for key in ('resource_memory', 'resource_cpu', 'resource_gpu')
                    if hasattr(resource, key)}
        return {
            'resource_memory': str(data.get('resource_memory', '2G')),
            'resource_cpu': str(data.get('resource_cpu', '2')),
            'resource_gpu': str(data.get('resource_gpu', '0')),
        }

    def info(self):
        """生成可写入 myapp/init/init-aihub.json 及 /register 接口的卡片字典。"""
        resource = self._resource_dict()
        return {
            'doc': self.doc or '/tree/main/aihub/deep-learning/%s' % self.name,
            'name': self.name,
            'label': self.label,
            'describe': self.describe,
            'field': self.field,
            'scenes': self.scenes,
            'type': self.type_,
            'status': self.status,
            'version': self.version,
            'uuid': '%s-%s' % (self.name, self.version),
            'pic': self.pic,
            'hot': str(self.hot),
            'price': str(self.price),
            'images': self.images,
            'source': self.source,
            'dataset': {'inputs': [field.to_dict() for field in self.train_inputs]},
            'notebook': {
                'images': self.images,
                'volume_mount': 'kubeflow-user-workspace(pvc):/mnt',
                **resource,
            },
            'train': {
                'inputs': [field.to_dict() for field in self.train_inputs],
                'args': {field.name: str(field.default) for field in self.train_inputs
                         if str(field.default) != ''},
                **resource,
            },
            'pre_train_model': {},
            'inference': {
                **resource,
                'type': 'web',
                'inputs': [field.to_dict() for field in self.inference_inputs],
                'outputs': list(self.inference_outputs or ['text']),
                'web_examples': list(self.web_examples or []),
            },
            'service': {'ports': '80'},
        }

    def write_info(self, path=None):
        """写 info.json 到应用目录（app.py 同级）或指定路径。"""
        if path is None:
            module = sys.modules.get(self.__class__.__module__)
            module_file = getattr(module, '__file__', None)
            base_dir = os.path.dirname(os.path.abspath(module_file)) if module_file else os.getcwd()
            path = os.path.join(base_dir, 'info.json')
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(self.info(), f, ensure_ascii=False, indent=2)
        return path

    # ---- 命令行入口 ----
    @staticmethod
    def _parse_signature_args(func, argv):
        parser = argparse.ArgumentParser(prog=func.__name__)
        signature = inspect.signature(func)
        for param in signature.parameters.values():
            if param.name == 'self' or param.kind in (param.VAR_KEYWORD, param.VAR_POSITIONAL):
                continue
            has_default = param.default is not inspect.Parameter.empty
            parser.add_argument('--%s' % param.name, dest=param.name, default=None if not has_default else param.default,
                                required=False)
        namespace = parser.parse_args(argv)
        kwargs = {}
        for param in signature.parameters.values():
            if param.name == 'self' or param.kind in (param.VAR_KEYWORD, param.VAR_POSITIONAL):
                continue
            value = getattr(namespace, param.name)
            if value is None:
                if param.default is inspect.Parameter.empty:
                    parser.error('缺少必填参数 --%s' % param.name)
                value = param.default
            kwargs[param.name] = value
        return kwargs

    def _parse_inference_args(self, argv):
        parser = argparse.ArgumentParser(prog='inference')
        fields = self.inference_inputs
        for field in fields:
            flag = field.name if field.name.startswith('--') else '--' + field.name
            parser.add_argument(flag, dest=field.name, default=field.default)
        namespace = parser.parse_args(argv)
        return {field.name: getattr(namespace, field.name) for field in fields}

    def start_web(self, argv=None):
        """web 子命令：加载模型（含按需下载 Hub 预训练权重）后启动 FastAPI + Gradio 服务。"""
        parser = argparse.ArgumentParser(prog='web')
        parser.add_argument('--save_model_dir', default=os.getenv('MODEL_PATH', ''))
        parser.add_argument('--host', default='0.0.0.0')
        parser.add_argument('--port', type=int, default=int(os.getenv('PORT', 80)))
        args = parser.parse_args(argv or [])
        self.write_info()
        pretrained_id = os.getenv('AIHUB_PRETRAINED_MODEL', '')
        if pretrained_id:
            from cubestudio.aihub.pretrained import download_snapshot
            self.pretrained_dir = download_snapshot(
                pretrained_id, source=os.getenv('AIHUB_PRETRAINED_SOURCE', 'modelscope'),
                cache_dir=os.getenv('AIHUB_PRETRAINED_DIR') or None)
        self.load_model(save_model_dir=args.save_model_dir or None)
        from cubestudio.aihub.web.server import serve
        return serve(self, host=args.host, port=args.port)

    def run(self):
        """按 sys.argv 子命令分发：web（默认）/train/dataset/inference/info。"""
        args = list(sys.argv[1:])
        if args and not args[0].startswith('-'):
            command, rest = args[0], args[1:]
        else:
            command, rest = 'web', args

        if command == 'info':
            path = self.write_info()
            print(path)
            return path
        if command == 'dataset':
            self.set_dataset(**self._parse_signature_args(self.set_dataset, rest))
            self.write_info()
            return None
        if command == 'train':
            self.train(**self._parse_signature_args(self.train, rest))
            self.write_info()
            return None
        if command == 'inference':
            kwargs = self._parse_inference_args(rest)
            self.load_model()
            result = self.inference(**kwargs)
            print(json.dumps(result, ensure_ascii=False, default=str))
            return result
        if command == 'web':
            return self.start_web(rest)
        raise ValueError('未知子命令: %s（支持 web/train/dataset/inference/info）' % command)
