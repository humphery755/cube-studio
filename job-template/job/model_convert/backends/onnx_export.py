# -*- coding: utf-8 -*-
"""ONNX 基线导出（所有 backend 的前置）。

yolo：ultralytics export（固定 imgsz=640/opset=12/dynamic/simplify/nms）。
torch：TorchScript / 完整 nn.Module 经 torch.onnx.export 动态轴导出 + 数值校验；
state_dict 需架构建模，首版显式报错（按需档，避免瞎猜架构）。
依赖函数内 import——未装时 backend 失败入清单（退出码 2），不 import 崩整进程。
"""
import os
import shutil


def convert(ctx):
    if ctx.model_type == 'yolo':
        from ultralytics import YOLO
        model = YOLO(ctx.model_path)
        produced = model.export(format='onnx', imgsz=640, opset=12, dynamic=True, simplify=True, nms=True)
        # ultralytics 无输出路径参数，产物落在 model_path 同目录——必须搬移到声明路径并校验存在
        src = str(produced) if produced else os.path.splitext(ctx.model_path)[0] + '.onnx'
        if not os.path.exists(src):
            raise RuntimeError('yolo 导出的 ONNX 产物不存在: %s' % src)
        os.makedirs(os.path.dirname(ctx.export_model_path) or '.', exist_ok=True)
        if os.path.abspath(src) != os.path.abspath(ctx.export_model_path):
            shutil.move(src, ctx.export_model_path)
        return [ctx.export_model_path]
    import torch
    model = load_model_from_file(ctx.model_path)
    example = torch.randn(1, 3, 224, 224)
    torch_to_onnx(model, example, ctx)
    verify_export(model, example, ctx.export_model_path)
    return [ctx.export_model_path]


def load_model_from_file(path):
    """仅安全加载：TorchScript 优先，其余走 weights_only=True。

    完整 nn.Module 的 pickle 反序列化可执行任意代码（RCE 面）——本算子不提供该路径，
    请先 `torch.jit.script/save` 转 TorchScript；state_dict 需架构建模，显式拒绝。
    """
    import torch
    try:
        return torch.jit.load(path, map_location='cpu')
    except Exception as jit_error:
        jit_reason = '%s: %s' % (type(jit_error).__name__, jit_error)
    try:
        obj = torch.load(path, map_location='cpu', weights_only=True)
    except Exception as load_error:
        raise ValueError(
            '无法安全加载 %s（TorchScript 失败: %s；weights_only 加载失败: %s: %s）。'
            '完整 nn.Module 请先 torch.jit.script/save 转 TorchScript'
            '（pickle 反序列化有代码执行风险，本算子不加载）'
            % (path, jit_reason, type(load_error).__name__, load_error)) from load_error
    if isinstance(obj, dict):
        raise ValueError('state_dict 输入需架构建模（首版为按需档；TorchScript 加载失败原因: %s）' % jit_reason)
    raise ValueError('仅支持 TorchScript 或 state_dict：完整 nn.Module 请先 torch.jit.script/save 转 TorchScript'
                     '（pickle 反序列化有代码执行风险，本算子不加载）')


def _io_names(raw, default):
    """逗号分隔 IO 名；none/空回落默认（平台会显式传 --input_name none）。"""
    if not raw or str(raw).strip().lower() == 'none':
        return [default]
    return [n.strip() for n in str(raw).split(',') if n.strip()] or [default]


def torch_to_onnx(model, example_input, ctx):
    import torch
    os.makedirs(os.path.dirname(ctx.export_model_path) or '.', exist_ok=True)
    input_names = _io_names(getattr(ctx, 'input_name', None), 'input')
    output_names = _io_names(getattr(ctx, 'output_name', None), 'output')
    kwargs = {'opset_version': 12, 'do_constant_folding': True,
              'input_names': input_names, 'output_names': output_names,
              'dynamic_axes': {input_names[0]: {0: 'batch', 2: 'height', 3: 'width'},
                               output_names[0]: {0: 'batch'}}}
    torch.onnx.export(model, example_input, ctx.export_model_path, **kwargs)


def verify_export(model, example_input, onnx_path, tol=1e-3):
    """导出后数值校验（onnxruntime vs torch 前向），超阈值显式报错。

    校验前 model.eval()（关闭 dropout/BN 训练态）；多输出逐个比对。
    """
    import torch
    import onnxruntime as ort
    from verify.numeric_check import assert_close
    if hasattr(model, 'eval'):
        model.eval()
    session = ort.InferenceSession(onnx_path)
    input_name = session.get_inputs()[0].name
    onnx_outs = session.run(None, {input_name: example_input.numpy()})
    with torch.no_grad():
        torch_out = model(example_input)
    torch_outs = list(torch_out) if isinstance(torch_out, (list, tuple)) else [torch_out]
    torch_outs = [o.numpy() if hasattr(o, 'numpy') else o for o in torch_outs]
    assert_close(torch_outs, onnx_outs, tol=tol)
