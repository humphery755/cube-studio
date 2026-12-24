# -*- coding: utf-8 -*-
"""OpenVINO（Intel CPU/iGPU）：ovc 转 BASE_openvino/model.xml + model.bin。"""
import os
import subprocess


def convert(ctx):
    out_dir = '%s_openvino' % ctx.base
    os.makedirs(out_dir, exist_ok=True)
    out_xml = os.path.join(out_dir, 'model.xml')
    result = subprocess.run(['ovc', ctx.export_model_path, '--output_model', out_xml],
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError('openvino 转换失败: %s' % (result.stderr or result.stdout)[-500:])
    return [out_xml]
