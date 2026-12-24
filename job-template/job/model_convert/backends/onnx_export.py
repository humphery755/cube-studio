# -*- coding: utf-8 -*-
"""ONNX 基线导出（所有 backend 的前置）。

yolo：ultralytics export（固定 imgsz=640/opset=12/dynamic/simplify/nms）。
torch：TorchScript / 完整 nn.Module 经 torch.onnx.export 动态轴导出 + 数值校验；
state_dict 需架构建模，首版显式报错（按需档，避免瞎猜架构）。
依赖函数内 import——未装时 backend 失败入清单（退出码 2），不 import 崩整进程。
"""
import os


def convert(ctx):
    if ctx.model_type == 'yolo':
        from ultralytics import YOLO
        model = YOLO(ctx.model_path)
        model.export(format='onnx', imgsz=640, opset=12, dynamic=True, simplify=True, nms=True)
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
    except Exception:
        pass
    obj = torch.load(path, map_location='cpu', weights_only=True)
    if isinstance(obj, dict):
        raise ValueError('state_dict 输入需架构建模（--arch），首版为按需档')
    raise ValueError('仅支持 TorchScript 或 state_dict：完整 nn.Module 请先 torch.jit.script/save 转 TorchScript'
                     '（pickle 反序列化有代码执行风险，本算子不加载）')


def torch_to_onnx(model, example_input, ctx):
    import torch
    os.makedirs(os.path.dirname(ctx.export_model_path) or '.', exist_ok=True)
    kwargs = {'opset_version': 12, 'do_constant_folding': True,
              'input_names': ['input'], 'output_names': ['output'],
              'dynamic_axes': {'input': {0: 'batch', 2: 'height', 3: 'width'},
                               'output': {0: 'batch'}}}
    torch.onnx.export(model, example_input, ctx.export_model_path, **kwargs)


def verify_export(model, example_input, onnx_path, tol=1e-3):
    """导出后数值校验（onnxruntime vs torch 前向），超阈值显式报错。"""
    import torch
    import onnxruntime as ort
    from verify.numeric_check import assert_close
    session = ort.InferenceSession(onnx_path)
    input_name = session.get_inputs()[0].name
    onnx_out = session.run(None, {input_name: example_input.numpy()})[0]
    with torch.no_grad():
        torch_out = model(example_input)
    if hasattr(torch_out, 'numpy'):
        torch_out = torch_out.numpy()
    assert_close(torch_out, onnx_out, tol=tol)
