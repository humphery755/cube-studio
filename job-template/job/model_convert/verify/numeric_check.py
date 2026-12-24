# -*- coding: utf-8 -*-
"""数值校验：torch 前向 vs ONNX 推理输出的误差阈值断言。

判定语义同 np.allclose：|a-b| <= atol + tol*|a|（默认 atol=1e-6）——纯相对误差会让近零输出
（sigmoid/检测头）假失败。支持单数组与多输出（list/tuple 逐个比对）。
"""


def _assert_one(a, b, tol, atol):
    import numpy as np
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    if a.shape != b.shape:
        raise ValueError('数值校验失败：输出形状不一致 %s vs %s' % (a.shape, b.shape))
    if not bool(np.all(np.abs(a - b) <= atol + tol * np.abs(a))):
        worst = float(np.max(np.abs(a - b) - (atol + tol * np.abs(a))))
        raise ValueError('数值校验失败：最大超限误差 %.6g（tol=%g atol=%g）' % (worst, tol, atol))


def assert_close(torch_outputs, onnx_outputs, tol=1e-3, atol=1e-6):
    if isinstance(torch_outputs, (list, tuple)) or isinstance(onnx_outputs, (list, tuple)):
        a_list = list(torch_outputs) if isinstance(torch_outputs, (list, tuple)) else [torch_outputs]
        b_list = list(onnx_outputs) if isinstance(onnx_outputs, (list, tuple)) else [onnx_outputs]
        if len(a_list) != len(b_list):
            raise ValueError('数值校验失败：输出个数不一致 %d vs %d' % (len(a_list), len(b_list)))
        for a, b in zip(a_list, b_list):
            _assert_one(a, b, tol, atol)
        return
    _assert_one(torch_outputs, onnx_outputs, tol, atol)
