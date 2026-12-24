# -*- coding: utf-8 -*-
"""数值校验：torch 前向 vs ONNX 推理输出的相对误差阈值断言。"""


def assert_close(torch_outputs, onnx_outputs, tol=1e-3):
    import numpy as np
    a = np.asarray(torch_outputs, dtype=np.float64)
    b = np.asarray(onnx_outputs, dtype=np.float64)
    if a.shape != b.shape:
        raise ValueError('数值校验失败：输出形状不一致 %s vs %s' % (a.shape, b.shape))
    denom = np.maximum(np.abs(a), 1e-8)
    max_rel = float((np.abs(a - b) / denom).max())
    if max_rel > tol:
        raise ValueError('数值校验失败：最大相对误差 %.6g 超阈值 %.6g' % (max_rel, tol))
    return max_rel
