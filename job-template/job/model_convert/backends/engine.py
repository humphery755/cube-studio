# -*- coding: utf-8 -*-
"""TensorRT Engine（NVIDIA GPU）：trtexec 构建 BASE-FP32.engine + BASE-FP16.engine。

engine 与构建时 GPU 架构强绑定，应在与部署目标同型号 GPU 上构建（无 GPU 时 trtexec 失败入清单）。
"""
import subprocess


def convert(ctx):
    outputs = []
    for precision in ('FP32', 'FP16'):
        out = '%s-%s.engine' % (ctx.base, precision)
        cmd = ['trtexec', '--onnx=' + ctx.export_model_path, '--saveEngine=' + out]
        if precision == 'FP16':
            cmd.append('--fp16')
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError('TensorRT engine(%s) 构建失败: %s' % (precision, (result.stderr or result.stdout)[-500:]))
        outputs.append(out)
    return outputs
