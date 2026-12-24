# -*- coding: utf-8 -*-
"""model_convert backend 注册表（首版四件；未构建的按需档由 start.py 显式拒绝）。"""
from . import engine, onnx_export, openvino, quantize

BACKENDS = {
    'onnx': onnx_export.convert,
    'quantize': quantize.convert,
    'openvino': openvino.convert,
    'engine': engine.convert,
}
