# -*- coding: utf-8 -*-
"""INT8 动态量化 ONNX（onnxruntime.quantization.quantize_dynamic，QInt8 per_channel）。"""


def convert(ctx):
    from onnxruntime.quantization import QuantType, quantize_dynamic
    output = '%s-int8.onnx' % ctx.base
    quantize_dynamic(model_input=ctx.export_model_path, model_output=output,
                     weight_type=QuantType.QInt8, per_channel=True)
    return [output]
