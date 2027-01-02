"""ml-server：sklearn / xgboost / PMML(R) 轻量推理服务。

对外保留 CubeStudio 官方文档契约（TFServing 风格、斜杠路径）：
  GET  /v1/models/<name>[/versions/<ver>]
  GET  /v1/models/<name>[/versions/<ver>]/metadata
  POST /v1/models/<name>[/versions/<ver>]/predict
启动：python server.py --config_path /config/config.json（端口默认 80）。

推理引擎不自研：sklearn / xgboost 交给 Seldon MLServer（Apache-2.0）运行时类加载与预测，
PMML 交给 pypmml（Apache-2.0，JPMML-Evaluator 封装）。本文件只做配置解析、HTTP 路由与
请求/响应格式适配。
"""
import argparse
import asyncio
import base64
import inspect
import json
import os
import shutil
import urllib.parse
import urllib.request

DEFAULT_PORT = 80
DEFAULT_CONFIG_PATH = 'config.json'
DEFAULT_CACHE_DIR = '/tmp/ml-server-models'

# 官方配置的 framework 字段与别名归一
FRAMEWORK_ALIASES = {
    'sklearn': 'sklearn',
    'xgb': 'xgboost',
    'xgboost': 'xgboost',
    'r': 'pmml',
    'pmml': 'pmml',
}

MODEL_NOT_EXIST = {"status": -1, "result": {}, "message": "model not exist"}


# ---------- 配置与参数（纯函数，单测直接导入） ----------

def parse_args(argv=None):
    parser = argparse.ArgumentParser(description='CubeStudio ml-server')
    parser.add_argument('--config_path', '--config-path', dest='config_path',
                        default=os.environ.get('CONFIG_PATH', DEFAULT_CONFIG_PATH),
                        help='模型配置文件路径，默认 config.json（或环境变量 CONFIG_PATH）')
    parser.add_argument('--port', type=int, default=None,
                        help='监听端口，默认取配置里的 port，再取环境变量 PORT，最后 80')
    parser.add_argument('--host', default='0.0.0.0')
    return parser.parse_args(argv)


def resolve_port(cli_port, config_port):
    if cli_port is not None:
        return int(cli_port)
    if config_port is not None:
        return int(config_port)
    env_port = os.environ.get('PORT')
    if env_port:
        return int(env_port)
    return DEFAULT_PORT


def normalize_config(raw):
    """把官方配置归一为 (models, port)。

    兼容官方列表形态（多模型）与单模型对象形态（含 model_name/model_path/model_type/port）。
    framework/model_type 统一映射为 sklearn / xgboost / pmml；未知值直接报错。
    """
    if isinstance(raw, dict):
        port = raw.get('port')
        entries = raw['models'] if 'models' in raw else [raw]
    elif isinstance(raw, list):
        port = None
        entries = raw
    else:
        raise ValueError('config 必须是模型列表或对象')
    if not isinstance(entries, list) or not entries:
        raise ValueError('config 中模型列表不能为空')

    models = []
    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ValueError('config 第 %d 项不是对象' % idx)
        name = entry.get('name') or entry.get('model_name')
        model_path = entry.get('model_path')
        framework_raw = entry.get('framework') or entry.get('model_type')
        if not name:
            raise ValueError('config 第 %d 项缺少 name/model_name' % idx)
        if not model_path:
            raise ValueError('config 第 %d 项(%s)缺少 model_path' % (idx, name))
        if not framework_raw:
            raise ValueError('config 第 %d 项(%s)缺少 framework/model_type' % (idx, name))
        framework = FRAMEWORK_ALIASES.get(str(framework_raw).lower())
        if framework is None:
            raise ValueError('不支持的 framework/model_type: %s（支持 sklearn/xgb/xgboost/r/pmml）'
                             % framework_raw)
        models.append({
            'name': str(name),
            'model_path': str(model_path),
            'framework': framework,
            'raw_framework': str(framework_raw).lower(),
            'version': str(entry.get('version', '1')),
            'enable': bool(entry.get('enable', True)),
            'input': entry.get('input') or [],
            'output': entry.get('output') or [],
            'example': entry.get('example') or [],
        })
    return models, port


def load_config(path):
    with open(path, encoding='utf-8') as f:
        raw = json.load(f)
    return normalize_config(raw)


def find_model(models, name, version=None, include_disabled=False):
    for entry in models:
        if entry['name'] != name:
            continue
        if not include_disabled and not entry.get('enable', True):
            continue
        if version is not None and entry['version'] != version:
            continue
        return entry
    return None


# ---------- 请求体归一（纯函数，单测直接导入） ----------

def _cast_bool(value):
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ('1', 'true', 'yes', 'y')


def cast_input_value(value, field_spec):
    field_type = str(field_spec.get('type', '')).lower()
    if field_type == 'enum':
        choices = field_spec.get('choices')
        if choices is not None and value not in choices:
            raise ValueError('字段 %s 取值 %r 不在枚举 %s 中'
                             % (field_spec.get('name'), value, choices))
        return value
    if field_type == 'int':
        if isinstance(value, bool):
            raise ValueError('字段 %s 期望 int，收到 bool' % field_spec.get('name'))
        try:
            return int(value)
        except (TypeError, ValueError):
            raise ValueError('字段 %s 期望 int，收到 %r' % (field_spec.get('name'), value))
    if field_type == 'float':
        try:
            return float(value)
        except (TypeError, ValueError):
            raise ValueError('字段 %s 期望 float，收到 %r' % (field_spec.get('name'), value))
    if field_type == 'str':
        return str(value)
    if field_type == 'bool':
        return _cast_bool(value)
    if field_type not in ('', 'any'):
        raise ValueError('字段 %s 类型不支持: %s' % (field_spec.get('name'), field_type))
    return value


def build_instances(payload, input_schema):
    """把请求体收敛为按 input schema 校验后的实例 dict 列表。"""
    if payload is None:
        raise ValueError('请求体为空')
    if isinstance(payload, dict):
        for key in ('instances', 'inputs', 'data'):
            if key in payload:
                payload = payload[key]
                break
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list) or not payload:
        raise ValueError('predict 请求体必须是非空数组或对象')

    schema = [f for f in (input_schema or []) if isinstance(f, dict) and f.get('name')]
    field_by_name = {f['name']: f for f in schema}
    names = [f['name'] for f in schema]

    instances = []
    for row in payload:
        if isinstance(row, dict):
            if names:
                missing = [n for n in names if n not in row]
                if missing:
                    raise ValueError('缺少输入字段: %s' % ','.join(missing))
                instance = {n: cast_input_value(row[n], field_by_name[n]) for n in names}
            else:
                instance = dict(row)
        elif isinstance(row, list):
            if not names or len(row) != len(names):
                raise ValueError('数组形态输入需要与 input schema 字段数一致')
            instance = {n: cast_input_value(v, field_by_name[n]) for n, v in zip(names, row)}
        else:
            raise ValueError('不支持的实例类型: %s' % type(row).__name__)
        instances.append(instance)
    return instances


# ---------- 模型路径与运行时 ----------

def resolve_model_path(model_path, cache_dir=None):
    """本地路径原样返回；http/https 在线地址下载到缓存目录后返回本地路径。"""
    if model_path.startswith(('http://', 'https://')):
        cache_dir = cache_dir or os.environ.get('ML_SERVER_CACHE_DIR', DEFAULT_CACHE_DIR)
        os.makedirs(cache_dir, exist_ok=True)
        filename = os.path.basename(urllib.parse.urlparse(model_path).path) or 'model'
        dest = os.path.join(cache_dir, filename)
        tmp = dest + '.tmp'
        with urllib.request.urlopen(model_path, timeout=60) as resp, open(tmp, 'wb') as out:
            shutil.copyfileobj(resp, out)
        os.replace(tmp, dest)
        return dest
    if '://' in model_path:
        raise ValueError('不支持的 model_path 协议: %s' % model_path)
    return model_path


def _await(value):
    if inspect.isawaitable(value):
        return asyncio.run(value)
    return value


def _to_python(value):
    if value is None:
        return None
    if hasattr(value, 'tolist'):
        return _to_python(value.tolist())
    if hasattr(value, 'item') and not isinstance(value, (str, bytes, dict, list, tuple)):
        return value.item()
    if isinstance(value, dict):
        return {k: _to_python(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_python(v) for v in value]
    return value


def _datatype_code(values):
    if values and all(isinstance(v, bool) for v in values):
        return 'BOOL'
    if values and all(isinstance(v, int) and not isinstance(v, bool) for v in values):
        return 'INT32'
    if values and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
        return 'FP64'
    return 'BYTES'


def _extract_y(response):
    outputs = response.get('outputs') if isinstance(response, dict) else getattr(response, 'outputs', None)
    if not outputs and hasattr(response, 'model_dump'):
        outputs = response.model_dump().get('outputs')
    if not outputs:
        raise RuntimeError('mlserver predict 未返回任何输出')
    first = outputs[0]
    data = first.get('data') if isinstance(first, dict) else first.data
    return _to_python(data)


class ModelRuntime:
    """模型运行时适配：加载与推理委托 MLServer 运行时类 / pypmml，本类只做格式转换。"""

    def __init__(self, entry, local_path):
        self.entry = entry
        self.local_path = local_path
        self._runtime = None
        self._pmml = None

    def load(self):
        framework = self.entry['framework']
        if framework == 'pmml':
            from pypmml import Model
            self._pmml = Model.fromFile(self.local_path)
            return
        from mlserver.settings import ModelParameters, ModelSettings
        if framework == 'sklearn':
            from mlserver_sklearn import SKLearnModel as runtime_cls
        else:
            from mlserver_xgboost import XGBoostModel as runtime_cls
        settings = ModelSettings(
            name=self.entry['name'],
            implementation=runtime_cls.__module__ + '.' + runtime_cls.__name__,
            parameters=ModelParameters(uri=self.local_path, version=self.entry.get('version', '')),
        )
        runtime = runtime_cls(settings)
        _await(runtime.load())
        self._runtime = runtime

    def predict(self, instances):
        if self.entry['framework'] == 'pmml':
            results = [self._pmml.predict(inst) for inst in instances]
            return [_to_python(r) for r in results], None
        import pandas as pd
        from mlserver.types import Datatype, InferenceRequest, RequestInput
        names = [f['name'] for f in self.entry['input'] if isinstance(f, dict) and f.get('name')]
        if not names:
            names = list(instances[0].keys())
        frame = pd.DataFrame(instances, columns=names)
        model = getattr(self._runtime, '_model', None)
        if isinstance(model, dict) and 'pipeline' in model:
            # ml-process 模型 bundle：pipeline 为 sklearn Pipeline，label_encoder 负责还原原始标签
            predicted = model['pipeline'].predict(frame)
            if model.get('label_encoder') is not None:
                predicted = model['label_encoder'].inverse_transform(predicted)
            return _to_python(list(predicted)), self._predict_proba(frame)
        if model is not None and hasattr(model, 'predict'):
            # 直接用运行时已加载的 sklearn/xgboost 模型做 DataFrame 推理：
            # MLServer 的 np codec 只接受单个 2D 数值张量，承载不了多列混合 dtype 输入
            return _to_python(list(model.predict(frame))), self._predict_proba(frame)
        inputs = []
        for name in names:
            values = _to_python(frame[name].tolist())
            code = _datatype_code(values)
            if code == 'BYTES':
                # MLServer v2 协议中 BYTES 输入为 base64 编码字符串
                values = [base64.b64encode(str(v).encode('utf-8')).decode('ascii') for v in values]
            inputs.append(RequestInput(
                name=name,
                shape=[len(values)],
                datatype=getattr(Datatype, code),
                data=values,
            ))
        response = _await(self._runtime.predict(InferenceRequest(inputs=inputs)))
        return _extract_y(response), self._predict_proba(frame)

    def _predict_proba(self, frame):
        # sklearn 分类器带 predict_proba 时补充概率；MLServer 运行时内部模型对象仅用于取该方法
        model = getattr(self._runtime, '_model', None)
        if isinstance(model, dict) and 'pipeline' in model:
            model = model['pipeline']
        if model is None or not hasattr(model, 'predict_proba'):
            return None
        return _to_python(model.predict_proba(frame))


# ---------- HTTP 服务 ----------

def create_app(config_path, port=None):
    from flask import Flask, jsonify, request

    models, config_port = load_config(config_path)
    effective_port = resolve_port(port, config_port)

    runtimes = {}
    for entry in models:
        if not entry['enable']:
            continue
        runtime = ModelRuntime(entry, resolve_model_path(entry['model_path']))
        runtime.load()
        runtimes[(entry['name'], entry['version'])] = runtime

    app = Flask('ml-server')
    app.config['ML_SERVER_PORT'] = effective_port

    def model_status(name, version=None):
        matched = [m for m in models if m['name'] == name
                   and (version is None or m['version'] == version)]
        if not matched:
            return jsonify(MODEL_NOT_EXIST)
        return jsonify({
            'model_name': name,
            'model_version_status': [
                {'version': m['version'],
                 'state': 'AVAILABLE' if m['enable'] else 'UNAVAILABLE'}
                for m in matched
            ],
        })

    def model_metadata(name, version=None):
        entry = find_model(models, name, version)
        if entry is None:
            return jsonify(MODEL_NOT_EXIST)
        return jsonify({
            'status': 0,
            'message': 'success',
            'result': {
                'name': entry['name'],
                'version': entry['version'],
                'framework': entry['raw_framework'],
                'inputs': entry['input'],
                'outputs': entry['output'],
            },
        })

    def model_predict(name, version=None):
        entry = find_model(models, name, version)
        if entry is None:
            return jsonify(MODEL_NOT_EXIST)
        try:
            instances = build_instances(request.get_json(silent=True), entry['input'])
            runtime = runtimes[(entry['name'], entry['version'])]
            y, score = runtime.predict(instances)
        except ValueError as e:
            return jsonify({'status': -1, 'result': {}, 'message': str(e)}), 400
        except Exception as e:
            app.logger.exception('model %s predict 失败: %s', name, e)
            return jsonify({'status': -1, 'result': {}, 'message': str(e)}), 500
        return jsonify({
            'status': 0,
            'message': 'success',
            'result': {'y': _to_python(y), 'score': _to_python(score)},
        })

    def health():
        return jsonify({'status': 0, 'message': 'success', 'models': sorted(runtimes.keys())})

    app.add_url_rule('/health', 'health', health, methods=['GET'])
    app.add_url_rule('/v1/models/<name>', 'model_status', model_status, methods=['GET'])
    app.add_url_rule('/v1/models/<name>/versions/<version>', 'model_status_version',
                     model_status, methods=['GET'])
    app.add_url_rule('/v1/models/<name>/metadata', 'model_metadata',
                     model_metadata, methods=['GET'])
    app.add_url_rule('/v1/models/<name>/versions/<version>/metadata', 'model_metadata_version',
                     model_metadata, methods=['GET'])
    app.add_url_rule('/v1/models/<name>/predict', 'model_predict',
                     model_predict, methods=['POST'])
    app.add_url_rule('/v1/models/<name>/versions/<version>/predict', 'model_predict_version',
                     model_predict, methods=['POST'])
    return app


def main(argv=None):
    args = parse_args(argv)
    app = create_app(args.config_path, port=args.port)
    app.run(host=args.host, port=app.config['ML_SERVER_PORT'])


if __name__ == '__main__':
    main()
