"""可视化模型定义（DOC-23）构建/导出：把画布层 DAG 用 ONNX（Apache-2.0，onnx.helper 官方构图 API）编译成模型。

选型（2027-01-01）：画布用 React Flow（MIT，前端），模型构建/导出用 ONNX（轻量纯 Python，与仓库
job-template/job/model_convert 的 ONNX 链路一致；Keras/TensorFlow 体积过大不适合放进后端镜像）。
本模块只做层模板参数定义与层 -> ONNX 节点映射；图编辑在成熟图编辑库，训练/转换由后续算子负责。

层 DAG 约定（dag_json，与 ETL/visionPlus 画布同构）：
    {节点名: {'template': 层模板名, 'upstream': [上游节点名...], 'task-config': {参数: 值}}}

构建时：validate_dag 校验结构 -> 拓扑序逐层加 ONNX 节点 -> onnx.checker.check_model +
onnx.shape_inference.infer_shapes(strict_mode=True) 严格校验形状/类型（构建失败显式抛错）。
"""
import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper

DEFAULT_OPSET = 17
DEFAULT_INPUT_SHAPE = [1, 3, 32, 32]

# 层模板参数定义（type/item_type/label/require/choice/default/describe/editable/addable 与平台画布参数 schema 一致）
LAYER_SPECS = {
    'Conv1d': {
        'label': '一维卷积', 'group': '卷积层',
        'describe': 'Conv1d(in_channels, out_channels, kernel_size)',
        'params': {
            'in_channels': {'type': 'int', 'label': '输入通道', 'default': 1, 'require': 1, 'describe': '输入通道数'},
            'out_channels': {'type': 'int', 'label': '输出通道', 'default': 16, 'require': 1, 'describe': '输出通道数'},
            'kernel_size': {'type': 'str', 'label': '卷积核', 'default': '3', 'require': 1, 'describe': '卷积核大小（整数或逗号分隔）'},
            'stride': {'type': 'str', 'label': '步长', 'default': '1', 'require': 0, 'describe': '步长'},
            'padding': {'type': 'str', 'label': '填充', 'default': '0', 'require': 0, 'describe': '两侧填充'},
            'dilation': {'type': 'str', 'label': '空洞', 'default': '1', 'require': 0, 'describe': '空洞率'},
            'bias': {'type': 'bool', 'label': '偏置', 'default': True, 'require': 0, 'describe': '是否带偏置'},
        },
    },
    'Conv2d': {
        'label': '二维卷积', 'group': '卷积层',
        'describe': 'Conv2d(in_channels, out_channels, kernel_size)',
        'params': {
            'in_channels': {'type': 'int', 'label': '输入通道', 'default': 3, 'require': 1, 'describe': '输入通道数'},
            'out_channels': {'type': 'int', 'label': '输出通道', 'default': 16, 'require': 1, 'describe': '输出通道数'},
            'kernel_size': {'type': 'str', 'label': '卷积核', 'default': '3,3', 'require': 1, 'describe': '卷积核大小（整数或逗号分隔）'},
            'stride': {'type': 'str', 'label': '步长', 'default': '1,1', 'require': 0, 'describe': '步长'},
            'padding': {'type': 'str', 'label': '填充', 'default': '0,0', 'require': 0, 'describe': '两侧填充'},
            'dilation': {'type': 'str', 'label': '空洞', 'default': '1,1', 'require': 0, 'describe': '空洞率'},
            'bias': {'type': 'bool', 'label': '偏置', 'default': True, 'require': 0, 'describe': '是否带偏置'},
        },
    },
    'Conv3d': {
        'label': '三维卷积', 'group': '卷积层',
        'describe': 'Conv3d(in_channels, out_channels, kernel_size)',
        'params': {
            'in_channels': {'type': 'int', 'label': '输入通道', 'default': 1, 'require': 1, 'describe': '输入通道数'},
            'out_channels': {'type': 'int', 'label': '输出通道', 'default': 16, 'require': 1, 'describe': '输出通道数'},
            'kernel_size': {'type': 'str', 'label': '卷积核', 'default': '3,3,3', 'require': 1, 'describe': '卷积核大小（整数或逗号分隔）'},
            'stride': {'type': 'str', 'label': '步长', 'default': '1,1,1', 'require': 0, 'describe': '步长'},
            'padding': {'type': 'str', 'label': '填充', 'default': '0,0,0', 'require': 0, 'describe': '两侧填充'},
            'dilation': {'type': 'str', 'label': '空洞', 'default': '1,1,1', 'require': 0, 'describe': '空洞率'},
            'bias': {'type': 'bool', 'label': '偏置', 'default': True, 'require': 0, 'describe': '是否带偏置'},
        },
    },
    'ConvTranspose2d': {
        'label': '二维转置卷积', 'group': '卷积层',
        'describe': 'ConvTranspose2d(in_channels, out_channels, kernel_size)',
        'params': {
            'in_channels': {'type': 'int', 'label': '输入通道', 'default': 16, 'require': 1, 'describe': '输入通道数'},
            'out_channels': {'type': 'int', 'label': '输出通道', 'default': 3, 'require': 1, 'describe': '输出通道数'},
            'kernel_size': {'type': 'str', 'label': '卷积核', 'default': '2,2', 'require': 1, 'describe': '卷积核大小（整数或逗号分隔）'},
            'stride': {'type': 'str', 'label': '步长', 'default': '2,2', 'require': 0, 'describe': '步长'},
            'padding': {'type': 'str', 'label': '填充', 'default': '0,0', 'require': 0, 'describe': '两侧填充'},
            'bias': {'type': 'bool', 'label': '偏置', 'default': True, 'require': 0, 'describe': '是否带偏置'},
        },
    },
    'BatchNormalization': {
        'label': '批归一化', 'group': '归一化',
        'describe': 'BatchNormalization(num_features)',
        'params': {
            'num_features': {'type': 'int', 'label': '通道数', 'default': 16, 'require': 1, 'describe': '特征/通道数'},
            'epsilon': {'type': 'float', 'label': 'epsilon', 'default': 0.00001, 'require': 0, 'describe': '数值稳定项'},
        },
    },
    'LayerNormalization': {
        'label': '层归一化', 'group': '归一化',
        'describe': 'LayerNormalization(normalized_shape)',
        'params': {
            'normalized_shape': {'type': 'str', 'label': '归一化维度', 'default': '128', 'require': 1, 'describe': '归一化维度（整数或逗号分隔）'},
            'epsilon': {'type': 'float', 'label': 'epsilon', 'default': 0.00001, 'require': 0, 'describe': '数值稳定项'},
        },
    },
    'MaxPool1d': {
        'label': '一维最大池化', 'group': '池化层',
        'describe': 'MaxPool1d(kernel_size, stride)',
        'params': {
            'kernel_size': {'type': 'str', 'label': '池化核', 'default': '2', 'require': 1, 'describe': '池化核大小'},
            'stride': {'type': 'str', 'label': '步长', 'default': '2', 'require': 0, 'describe': '步长'},
            'padding': {'type': 'str', 'label': '填充', 'default': '0', 'require': 0, 'describe': '填充'},
        },
    },
    'MaxPool2d': {
        'label': '二维最大池化', 'group': '池化层',
        'describe': 'MaxPool2d(kernel_size, stride)',
        'params': {
            'kernel_size': {'type': 'str', 'label': '池化核', 'default': '2,2', 'require': 1, 'describe': '池化核大小'},
            'stride': {'type': 'str', 'label': '步长', 'default': '2,2', 'require': 0, 'describe': '步长'},
            'padding': {'type': 'str', 'label': '填充', 'default': '0,0', 'require': 0, 'describe': '填充'},
        },
    },
    'MaxPool3d': {
        'label': '三维最大池化', 'group': '池化层',
        'describe': 'MaxPool3d(kernel_size, stride)',
        'params': {
            'kernel_size': {'type': 'str', 'label': '池化核', 'default': '2,2,2', 'require': 1, 'describe': '池化核大小'},
            'stride': {'type': 'str', 'label': '步长', 'default': '2,2,2', 'require': 0, 'describe': '步长'},
            'padding': {'type': 'str', 'label': '填充', 'default': '0,0,0', 'require': 0, 'describe': '填充'},
        },
    },
    'AvgPool1d': {
        'label': '一维平均池化', 'group': '池化层',
        'describe': 'AvgPool1d(kernel_size, stride)',
        'params': {
            'kernel_size': {'type': 'str', 'label': '池化核', 'default': '2', 'require': 1, 'describe': '池化核大小'},
            'stride': {'type': 'str', 'label': '步长', 'default': '2', 'require': 0, 'describe': '步长'},
            'padding': {'type': 'str', 'label': '填充', 'default': '0', 'require': 0, 'describe': '填充'},
        },
    },
    'AvgPool2d': {
        'label': '二维平均池化', 'group': '池化层',
        'describe': 'AvgPool2d(kernel_size, stride)',
        'params': {
            'kernel_size': {'type': 'str', 'label': '池化核', 'default': '2,2', 'require': 1, 'describe': '池化核大小'},
            'stride': {'type': 'str', 'label': '步长', 'default': '2,2', 'require': 0, 'describe': '步长'},
            'padding': {'type': 'str', 'label': '填充', 'default': '0,0', 'require': 0, 'describe': '填充'},
        },
    },
    'AvgPool3d': {
        'label': '三维平均池化', 'group': '池化层',
        'describe': 'AvgPool3d(kernel_size, stride)',
        'params': {
            'kernel_size': {'type': 'str', 'label': '池化核', 'default': '2,2,2', 'require': 1, 'describe': '池化核大小'},
            'stride': {'type': 'str', 'label': '步长', 'default': '2,2,2', 'require': 0, 'describe': '步长'},
            'padding': {'type': 'str', 'label': '填充', 'default': '0,0,0', 'require': 0, 'describe': '填充'},
        },
    },
    'GlobalAveragePool': {
        'label': '全局平均池化', 'group': '池化层',
        'describe': 'GlobalAveragePool()',
        'params': {},
    },
    'Activation': {
        'label': '激活函数', 'group': '基础层',
        'describe': 'Activation(ReLU/Sigmoid/Tanh/LeakyReLU/Elu/Softmax/GELU)',
        'params': {
            'activation': {'type': 'str', 'label': '激活函数', 'default': 'ReLU', 'require': 1,
                           'choice': ['ReLU', 'Sigmoid', 'Tanh', 'LeakyReLU', 'Elu', 'Softmax', 'GELU'],
                           'describe': '激活函数类型'},
            'alpha': {'type': 'float', 'label': 'alpha', 'default': 0.01, 'require': 0, 'describe': 'LeakyReLU/Elu 系数'},
            'axis': {'type': 'int', 'label': 'Softmax 轴', 'default': -1, 'require': 0, 'describe': 'Softmax 轴'},
        },
    },
    'Dropout': {
        'label': 'Dropout', 'group': '基础层',
        'describe': 'Dropout(ratio)（推理导出为恒等）',
        'params': {
            'ratio': {'type': 'float', 'label': '丢弃比例', 'default': 0.5, 'require': 0, 'describe': '丢弃比例'},
        },
    },
    'Flatten': {
        'label': '展平', 'group': '基础层',
        'describe': 'Flatten(axis=1)',
        'params': {
            'axis': {'type': 'int', 'label': '起始轴', 'default': 1, 'require': 0, 'describe': '展平起始轴'},
        },
    },
    'Reshape': {
        'label': '重塑', 'group': '基础层',
        'describe': 'Reshape(shape)',
        'params': {
            'shape': {'type': 'str', 'label': '目标形状', 'default': '-1', 'require': 1, 'describe': '目标形状（逗号分隔，-1/0 按 ONNX 语义）'},
        },
    },
    'Linear': {
        'label': '全连接', 'group': '基础层',
        'describe': 'Linear(in_features, out_features)',
        'params': {
            'in_features': {'type': 'int', 'label': '输入维度', 'default': 128, 'require': 1, 'describe': '输入特征维度'},
            'out_features': {'type': 'int', 'label': '输出维度', 'default': 10, 'require': 1, 'describe': '输出特征维度'},
            'bias': {'type': 'bool', 'label': '偏置', 'default': True, 'require': 0, 'describe': '是否带偏置'},
        },
    },
    'RNN': {
        'label': 'RNN 层', 'group': '循环层',
        'describe': 'RNN(input_size, hidden_size)',
        'params': {
            'input_size': {'type': 'int', 'label': '输入维度', 'default': 128, 'require': 1, 'describe': '输入特征维度'},
            'hidden_size': {'type': 'int', 'label': '隐藏维度', 'default': 128, 'require': 1, 'describe': '隐藏状态维度'},
        },
    },
    'LSTM': {
        'label': 'LSTM 层', 'group': '循环层',
        'describe': 'LSTM(input_size, hidden_size)',
        'params': {
            'input_size': {'type': 'int', 'label': '输入维度', 'default': 128, 'require': 1, 'describe': '输入特征维度'},
            'hidden_size': {'type': 'int', 'label': '隐藏维度', 'default': 128, 'require': 1, 'describe': '隐藏状态维度'},
        },
    },
    'GRU': {
        'label': 'GRU 层', 'group': '循环层',
        'describe': 'GRU(input_size, hidden_size)',
        'params': {
            'input_size': {'type': 'int', 'label': '输入维度', 'default': 128, 'require': 1, 'describe': '输入特征维度'},
            'hidden_size': {'type': 'int', 'label': '隐藏维度', 'default': 128, 'require': 1, 'describe': '隐藏状态维度'},
        },
    },
    'SelfAttention': {
        'label': '自注意力', 'group': '注意力',
        'describe': 'SelfAttention(embed_dim, num_heads)',
        'params': {
            'embed_dim': {'type': 'int', 'label': '嵌入维度', 'default': 128, 'require': 1, 'describe': '输入/输出嵌入维度'},
            'num_heads': {'type': 'int', 'label': '头数', 'default': 4, 'require': 1, 'describe': '注意力头数（整除嵌入维度）'},
        },
    },
    'Identity': {
        'label': '恒等', 'group': '基础层',
        'describe': 'Identity()',
        'params': {},
    },
}

# 8 种网络模型引擎 -> 可用层模板（层模板按引擎给出，见文档 可视化模型定义）
ENGINE_LAYERS = {
    'CNN': ['Conv2d', 'Conv1d', 'Conv3d', 'ConvTranspose2d', 'BatchNormalization', 'MaxPool2d', 'MaxPool1d',
            'MaxPool3d', 'AvgPool2d', 'AvgPool1d', 'AvgPool3d', 'GlobalAveragePool', 'Activation', 'Dropout',
            'Flatten', 'Linear', 'Reshape', 'Identity'],
    'DNN': ['Linear', 'BatchNormalization', 'LayerNormalization', 'Activation', 'Dropout', 'Flatten', 'Reshape', 'Identity'],
    'RNN': ['RNN', 'Linear', 'Activation', 'Dropout', 'Flatten', 'Reshape', 'Identity'],
    'LSTM': ['LSTM', 'Linear', 'Activation', 'Dropout', 'Flatten', 'Reshape', 'Identity'],
    'GRU': ['GRU', 'Linear', 'Activation', 'Dropout', 'Flatten', 'Reshape', 'Identity'],
    'Autoencoder': ['Linear', 'Conv2d', 'ConvTranspose2d', 'BatchNormalization', 'Activation', 'Dropout',
                    'Reshape', 'Flatten', 'Identity'],
    'Transformer': ['Linear', 'LayerNormalization', 'SelfAttention', 'Activation', 'Dropout', 'Reshape',
                    'Flatten', 'Identity'],
    'GNN': ['Linear', 'LayerNormalization', 'Activation', 'Dropout', 'Reshape', 'Flatten', 'Identity'],
}


def template_list_for_engine(workflow):
    """按引擎组装画布模板列表（结构与 ETL 模板一致：templte_list = 分组 -> 层模板数组）。"""
    if workflow not in ENGINE_LAYERS:
        raise ValueError('不支持的网络模型引擎: %s' % workflow)
    groups = {}
    order = []
    for layer_name in ENGINE_LAYERS[workflow]:
        spec = LAYER_SPECS[layer_name]
        group = spec['group']
        if group not in groups:
            groups[group] = []
            order.append(group)
        params = {}
        for param_name, schema in spec['params'].items():
            params[param_name] = {
                'type': schema.get('type', 'str'),
                'item_type': schema.get('type', 'str'),
                'label': schema.get('label', param_name),
                'require': schema.get('require', 0),
                'choice': schema.get('choice', []),
                'range': '',
                'default': schema.get('default', ''),
                'placeholder': '',
                'describe': schema.get('describe', ''),
                'editable': 1,
                'addable': 1,
            }
        groups[group].append({
            'template_name': layer_name,
            'label': spec['label'],
            'describe': spec['describe'],
            'help_url': '',
            'templte_ui_config': {'参数': params},
        })
    return {
        'message': 'success',
        'workflow': workflow,
        'template_group_order': order,
        'templte_list': groups,
    }


def _parse_int(value, default=None, name='参数'):
    if value in (None, ''):
        return default
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError('%s 必须为整数: %r' % (name, value))


def _parse_float(value, default=0.0, name='参数'):
    if value in (None, ''):
        return default
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError('%s 必须为数值: %r' % (name, value))


def _parse_bool(value, default=True):
    if value in (None, ''):
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ('1', 'true', 'yes', 'on')


def _parse_int_list(value, default, dims, name='参数'):
    if value in (None, ''):
        values = list(default)
    elif isinstance(value, (list, tuple)):
        values = [int(v) for v in value]
    else:
        parts = [p.strip() for p in str(value).replace('，', ',').split(',') if p.strip()]
        try:
            values = [int(p) for p in parts]
        except ValueError:
            raise ValueError('%s 必须为逗号分隔整数: %r' % (name, value))
    if len(values) == 1 and dims > 1:
        values = values * dims
    if len(values) != dims:
        raise ValueError('%s 需要 %d 个值: %r' % (name, dims, value))
    return values


class _OnnxGraphBuilder:
    def __init__(self, opset):
        self.opset = opset
        self.nodes = []
        self.initializers = []
        self._counter = 0
        self._rng = np.random.default_rng(20270101)

    def unique(self, prefix):
        self._counter += 1
        return '%s_%d' % (prefix, self._counter)

    def tensor(self, array, name=None, dtype=np.float32):
        name = name or self.unique('const')
        arr = np.asarray(array, dtype=dtype)
        self.initializers.append(numpy_helper.from_array(arr, name=name))
        return name

    def weight(self, shape, name=None):
        name = name or self.unique('weight')
        arr = (self._rng.standard_normal(shape) * 0.01).astype(np.float32)
        self.initializers.append(numpy_helper.from_array(arr, name=name))
        return name

    def add(self, op_type, inputs, name=None, outputs=None, **attrs):
        if outputs is None:
            outputs = [self.unique('t')]
        node_name = self.unique((name or op_type).lower())
        self.nodes.append(helper.make_node(op_type, inputs, outputs, name=node_name, **attrs))
        return outputs[0]


def _activation_name(kind):
    mapping = {
        'ReLU': 'Relu', 'relu': 'Relu', 'Sigmoid': 'Sigmoid', 'sigmoid': 'Sigmoid',
        'Tanh': 'Tanh', 'tanh': 'Tanh', 'LeakyReLU': 'LeakyReLU', 'LeakyRelu': 'LeakyRelu',
        'Elu': 'Elu', 'ELU': 'Elu', 'Softmax': 'Softmax', 'softmax': 'Softmax',
    }
    return mapping.get(kind, kind)


def _build_activation(builder, node_name, x, params):
    kind = str(params.get('activation') or 'ReLU')
    if kind in ('GELU', 'Gelu', 'gelu'):
        # 0.5 * x * (1 + erf(x / sqrt(2)))
        inv_sqrt2 = builder.tensor(np.array(1.0 / np.sqrt(2.0), dtype=np.float32))
        one = builder.tensor(np.array(1.0, dtype=np.float32))
        half = builder.tensor(np.array(0.5, dtype=np.float32))
        pooled = builder.add('Div', [x, inv_sqrt2], name=node_name + '_div')
        erf = builder.add('Erf', [pooled], name=node_name + '_erf')
        added = builder.add('Add', [erf, one], name=node_name + '_add')
        scaled = builder.add('Mul', [x, added], name=node_name + '_mul')
        return builder.add('Mul', [scaled, half], name=node_name)
    op = _activation_name(kind)
    attrs = {}
    if op == 'LeakyRelu':
        attrs['alpha'] = _parse_float(params.get('alpha'), 0.01, 'alpha')
    elif op == 'Elu':
        attrs['alpha'] = _parse_float(params.get('alpha'), 1.0, 'alpha')
    elif op == 'Softmax':
        attrs['axis'] = _parse_int(params.get('axis'), -1, 'axis')
    elif op not in ('Relu', 'Sigmoid', 'Tanh'):
        raise ValueError('不支持的激活函数: %s' % kind)
    return builder.add(op, [x], name=node_name, **attrs)


def _linear_apply(builder, node_name, x, in_features, out_features, bias=True):
    """全连接（PyTorch Linear 语义）：MatMul(x, W[in, out]) + Add(bias[out])，支持任意 >=2 维输入。"""
    weight = builder.weight([in_features, out_features], name=node_name + '_weight')
    out = builder.add('MatMul', [x, weight], name=node_name + '_matmul')
    if bias:
        bias_name = builder.tensor(np.zeros([out_features], dtype=np.float32), name=node_name + '_bias')
        out = builder.add('Add', [out, bias_name], name=node_name)
    return out


def _build_linear(builder, node_name, x, params):
    in_features = _parse_int(params.get('in_features'), None, 'in_features')
    out_features = _parse_int(params.get('out_features'), None, 'out_features')
    if not in_features or not out_features:
        raise ValueError('Linear 需要提供 in_features / out_features')
    return _linear_apply(builder, node_name, x, in_features, out_features, _parse_bool(params.get('bias'), True))


def _build_conv(builder, node_name, x, params, rank, transpose=False):
    in_channels = _parse_int(params.get('in_channels'), None, 'in_channels')
    out_channels = _parse_int(params.get('out_channels'), None, 'out_channels')
    if not in_channels or not out_channels:
        raise ValueError('卷积层需要提供 in_channels / out_channels')
    kernel = _parse_int_list(params.get('kernel_size'), [3] * rank, rank, 'kernel_size')
    stride = _parse_int_list(params.get('stride'), [1] * rank, rank, 'stride')
    padding = _parse_int_list(params.get('padding'), [0] * rank, rank, 'padding')
    if transpose:
        weight = builder.weight([in_channels, out_channels] + kernel, name=node_name + '_weight')
        op = 'ConvTranspose'
    else:
        dilation = _parse_int_list(params.get('dilation'), [1] * rank, rank, 'dilation')
        weight = builder.weight([out_channels, in_channels] + kernel, name=node_name + '_weight')
        op = 'Conv'
    inputs = [x, weight]
    if _parse_bool(params.get('bias'), True):
        inputs.append(builder.tensor(np.zeros([out_channels], dtype=np.float32), name=node_name + '_bias'))
    attrs = {
        'kernel_shape': kernel,
        'strides': stride,
        # ONNX pads = [begin...] + [end...]（PyTorch padding 两侧对称）
        'pads': padding + padding,
    }
    if not transpose:
        attrs['dilations'] = dilation
    return builder.add(op, inputs, name=node_name, **attrs)


def _build_batch_norm(builder, node_name, x, params):
    num_features = _parse_int(params.get('num_features'), None, 'num_features')
    if not num_features:
        raise ValueError('BatchNormalization 需要提供 num_features')
    scale = builder.tensor(np.ones([num_features], dtype=np.float32), name=node_name + '_scale')
    bias = builder.tensor(np.zeros([num_features], dtype=np.float32), name=node_name + '_bias')
    mean = builder.tensor(np.zeros([num_features], dtype=np.float32), name=node_name + '_mean')
    var = builder.tensor(np.ones([num_features], dtype=np.float32), name=node_name + '_var')
    epsilon = _parse_float(params.get('epsilon'), 1e-5, 'epsilon')
    return builder.add('BatchNormalization', [x, scale, bias, mean, var], name=node_name,
                       epsilon=epsilon, training_mode=0)


def _build_layer_norm(builder, node_name, x, params):
    shape = _parse_int_list(params.get('normalized_shape'), [128], 1, 'normalized_shape')
    norm_shape = [shape[0]] if len(shape) == 1 else shape
    scale = builder.tensor(np.ones(norm_shape, dtype=np.float32), name=node_name + '_scale')
    bias = builder.tensor(np.zeros(norm_shape, dtype=np.float32), name=node_name + '_bias')
    epsilon = _parse_float(params.get('epsilon'), 1e-5, 'epsilon')
    return builder.add('LayerNormalization', [x, scale, bias], name=node_name, axis=-1, epsilon=epsilon)


def _build_pool(builder, node_name, x, params, rank, mode):
    kernel = _parse_int_list(params.get('kernel_size'), [2] * rank, rank, 'kernel_size')
    stride = _parse_int_list(params.get('stride'), kernel, rank, 'stride')
    padding = _parse_int_list(params.get('padding'), [0] * rank, rank, 'padding')
    return builder.add(mode, [x], name=node_name, kernel_shape=kernel, strides=stride,
                       pads=padding + padding)


def _build_global_avg_pool(builder, node_name, x, params):
    return builder.add('GlobalAveragePool', [x], name=node_name)


def _build_dropout(builder, node_name, x, params):
    # 导出用于推理：Dropout 等价恒等
    return builder.add('Identity', [x], name=node_name)


def _build_flatten(builder, node_name, x, params):
    return builder.add('Flatten', [x], name=node_name, axis=_parse_int(params.get('axis'), 1, 'axis'))


def _build_reshape(builder, node_name, x, params):
    raw_shape = params.get('shape')
    if raw_shape in (None, ''):
        shape = [-1]
    elif isinstance(raw_shape, (list, tuple)):
        shape = [int(v) for v in raw_shape]
    else:
        parts = [p.strip() for p in str(raw_shape).replace('，', ',').split(',') if p.strip()]
        try:
            shape = [int(p) for p in parts]
        except ValueError:
            raise ValueError('shape 必须为逗号分隔整数: %r' % (raw_shape,))
    shape_const = builder.tensor(np.array(shape, dtype=np.int64), name=node_name + '_shape', dtype=np.int64)
    return builder.add('Reshape', [x, shape_const], name=node_name)


def _build_identity(builder, node_name, x, params):
    return builder.add('Identity', [x], name=node_name)


def _build_rnn_family(op):
    gates = {'RNN': 1, 'GRU': 3, 'LSTM': 4}[op]

    def builder_fn(builder, node_name, x, params):
        hidden = _parse_int(params.get('hidden_size'), None, 'hidden_size')
        if not hidden:
            raise ValueError('%s 需要提供 hidden_size' % op)
        input_size = _parse_int(params.get('input_size'), hidden, 'input_size')
        w = builder.weight([1, gates * hidden, input_size], name=node_name + '_W')
        r = builder.weight([1, gates * hidden, hidden], name=node_name + '_R')
        return builder.add(op, [x, w, r], name=node_name, hidden_size=hidden)

    return builder_fn


def _build_self_attention(builder, node_name, x, params):
    embed = _parse_int(params.get('embed_dim'), None, 'embed_dim')
    heads = _parse_int(params.get('num_heads'), None, 'num_heads')
    if not embed or not heads:
        raise ValueError('SelfAttention 需要提供 embed_dim / num_heads')
    if embed % heads != 0:
        raise ValueError('embed_dim(%s) 必须能被 num_heads(%s) 整除' % (embed, heads))
    head_dim = embed // heads

    q = _linear_apply(builder, node_name + '_q', x, embed, embed)
    k = _linear_apply(builder, node_name + '_k', x, embed, embed)
    v = _linear_apply(builder, node_name + '_v', x, embed, embed)
    split_shape = builder.tensor(np.array([0, 0, heads, head_dim], dtype=np.int64),
                                 name=node_name + '_split_shape', dtype=np.int64)
    q = builder.add('Reshape', [q, split_shape], name=node_name + '_q_reshape')
    k = builder.add('Reshape', [k, split_shape], name=node_name + '_k_reshape')
    v = builder.add('Reshape', [v, split_shape], name=node_name + '_v_reshape')
    q = builder.add('Transpose', [q], name=node_name + '_q_trans', perm=[0, 2, 1, 3])
    k = builder.add('Transpose', [k], name=node_name + '_k_trans', perm=[0, 2, 3, 1])
    v = builder.add('Transpose', [v], name=node_name + '_v_trans', perm=[0, 2, 1, 3])
    scores = builder.add('MatMul', [q, k], name=node_name + '_scores')
    scale = builder.tensor(np.array(1.0 / np.sqrt(head_dim), dtype=np.float32), name=node_name + '_scale_val')
    scores = builder.add('Mul', [scores, scale], name=node_name + '_scaled')
    weights = builder.add('Softmax', [scores], name=node_name + '_softmax', axis=-1)
    context = builder.add('MatMul', [weights, v], name=node_name + '_context')
    context = builder.add('Transpose', [context], name=node_name + '_context_trans', perm=[0, 2, 1, 3])
    merge_shape = builder.tensor(np.array([0, 0, embed], dtype=np.int64),
                                 name=node_name + '_merge_shape', dtype=np.int64)
    context = builder.add('Reshape', [context, merge_shape], name=node_name + '_merged')
    return _linear_apply(builder, node_name + '_out', context, embed, embed)


LAYER_BUILDERS = {
    'Conv1d': lambda b, n, x, p: _build_conv(b, n, x, p, 1),
    'Conv2d': lambda b, n, x, p: _build_conv(b, n, x, p, 2),
    'Conv3d': lambda b, n, x, p: _build_conv(b, n, x, p, 3),
    'ConvTranspose2d': lambda b, n, x, p: _build_conv(b, n, x, p, 2, transpose=True),
    'BatchNormalization': _build_batch_norm,
    'LayerNormalization': _build_layer_norm,
    'MaxPool1d': lambda b, n, x, p: _build_pool(b, n, x, p, 1, 'MaxPool'),
    'MaxPool2d': lambda b, n, x, p: _build_pool(b, n, x, p, 2, 'MaxPool'),
    'MaxPool3d': lambda b, n, x, p: _build_pool(b, n, x, p, 3, 'MaxPool'),
    'AvgPool1d': lambda b, n, x, p: _build_pool(b, n, x, p, 1, 'AveragePool'),
    'AvgPool2d': lambda b, n, x, p: _build_pool(b, n, x, p, 2, 'AveragePool'),
    'AvgPool3d': lambda b, n, x, p: _build_pool(b, n, x, p, 3, 'AveragePool'),
    'GlobalAveragePool': _build_global_avg_pool,
    'Activation': _build_activation,
    'Dropout': _build_dropout,
    'Flatten': _build_flatten,
    'Reshape': _build_reshape,
    'Linear': _build_linear,
    'RNN': _build_rnn_family('RNN'),
    'LSTM': _build_rnn_family('LSTM'),
    'GRU': _build_rnn_family('GRU'),
    'SelfAttention': _build_self_attention,
    'Identity': _build_identity,
}


def validate_dag(dag_json):
    """校验层 DAG 并返回 (拓扑序节点名列表, 节点字典)。结构问题显式抛 ValueError。"""
    if isinstance(dag_json, str):
        import json
        dag_json = json.loads(dag_json) if dag_json.strip() else {}
    if not isinstance(dag_json, dict) or not dag_json:
        raise ValueError('模型结构 dag_json 为空（至少需要一个层节点）')
    for name, node in dag_json.items():
        if not isinstance(node, dict):
            raise ValueError('节点 %s 定义必须是对象' % name)
        template = node.get('template')
        if template not in LAYER_BUILDERS:
            raise ValueError('节点 %s 的层模板 %r 不支持（可用: %s）' % (name, template, ', '.join(sorted(LAYER_BUILDERS))))
        upstream = node.get('upstream') or []
        if not isinstance(upstream, list):
            raise ValueError('节点 %s 的 upstream 必须是列表' % name)
        for up in upstream:
            if up not in dag_json:
                raise ValueError('节点 %s 的上游 %s 不存在' % (name, up))
            if up == name:
                raise ValueError('节点 %s 不能依赖自身' % name)
        if len(upstream) > 1:
            # 当前层模板（Gemm/Conv/...）均为单输入算子；多输入融合层不在 ONNX 构建范围
            raise ValueError('节点 %s 有多个上游 %s，当前层模板仅支持单输入' % (name, upstream))
    roots = [name for name, node in dag_json.items() if not (node.get('upstream') or [])]
    if len(roots) != 1:
        raise ValueError('模型需要且只能有一个输入层（无上游的节点），当前: %s' % roots)
    # Kahn 拓扑排序 + 环检测
    indegree = {name: len(node.get('upstream') or []) for name, node in dag_json.items()}
    downstream = {name: [] for name in dag_json}
    for name, node in dag_json.items():
        for up in node.get('upstream') or []:
            downstream[up].append(name)
    queue = [name for name, degree in indegree.items() if degree == 0]
    order = []
    while queue:
        current = queue.pop(0)
        order.append(current)
        for child in downstream[current]:
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)
    if len(order) != len(dag_json):
        raise ValueError('模型结构存在环，无法拓扑排序: %s' % sorted(set(dag_json) - set(order)))
    tails = [name for name in dag_json if not downstream[name]]
    if len(tails) != 1:
        raise ValueError('模型需要且只能有一个输出层（无下游的节点），当前: %s' % tails)
    return order, dag_json


def _node_params(node):
    return node.get('task-config') or node.get('params') or {}


def build_onnx_model(workflow, dag_json, config=None):
    """按层 DAG 构建 ONNX 模型（未训练权重，结构可 checker + 严格 shape inference 校验）。"""
    config = config or {}
    if isinstance(config, str):
        import json
        config = json.loads(config) if config.strip() else {}
    opset = _parse_int(config.get('opset'), DEFAULT_OPSET, 'opset')
    input_name = str(config.get('input_name') or 'input')
    output_name = str(config.get('output_name') or 'output')
    input_shape = config.get('input_shape') or DEFAULT_INPUT_SHAPE
    if isinstance(input_shape, str):
        input_shape = [int(p.strip()) for p in input_shape.replace('，', ',').split(',') if p.strip()]
    input_shape = [int(v) for v in input_shape]

    order, nodes = validate_dag(dag_json)
    builder = _OnnxGraphBuilder(opset)
    outputs = {}
    for name in order:
        node = nodes[name]
        template = node['template']
        upstream = node.get('upstream') or []
        layer_input = outputs[upstream[0]] if upstream else input_name
        outputs[name] = LAYER_BUILDERS[template](builder, name, layer_input, _node_params(node))
    last_output = outputs[order[-1]]
    if last_output != output_name:
        builder.add('Identity', [last_output], name=output_name, outputs=[output_name])

    graph = helper.make_graph(
        builder.nodes,
        'model_define_%s' % workflow,
        [helper.make_tensor_value_info(input_name, TensorProto.FLOAT, input_shape)],
        [helper.make_empty_tensor_value_info(output_name)],
        initializer=builder.initializers,
    )
    model = helper.make_model(
        graph,
        opset_imports=[helper.make_opsetid('', opset)],
        producer_name='cube-studio-model-define',
    )
    # 严格形状/类型推导：层参数与输入形状不匹配（如 in_channels 配错）在此显式报错，
    # 同时把推导出的输出类型/形状回填到 graph.output
    model = onnx.shape_inference.infer_shapes(model, check_type=True, strict_mode=True, data_prop=False)
    onnx.checker.check_model(model)
    return model


def export_onnx_bytes(workflow, dag_json, config=None):
    """导出 ONNX 模型字节串（调用方落盘/入库）。"""
    return build_onnx_model(workflow, dag_json, config).SerializeToString()


def output_shape(model):
    """取严格形状推导后的模型输出维度列表（校验/展示用）。"""
    output = model.graph.output[0]
    return [d.dim_value if d.dim_value else (d.dim_param or None)
            for d in output.type.tensor_type.shape.dim]
