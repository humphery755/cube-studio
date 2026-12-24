# -*- coding: utf-8 -*-
"""model_convert 模型转换算子（S2）入口。

PyTorch/YOLO → ONNX（基线，自动包含）→ 按 --export_format 分发到各 backend。
backend 错误隔离：单个失败不影响其它格式；只要有失败，进程以退出码 2 结束（流水线可判定）。
参数契约对齐官方 05-任务模板/06-模型服务化.md model-convert 节。
"""
import argparse
import sys
import traceback
from types import SimpleNamespace

ALL_FORMATS = ('onnx', 'openvino', 'ncnn', 'mnn', 'tflite', 'rknn', 'engine', 'lib')
# 首版镜像未构建的按需档：声明了也显式失败（不静默跳过）
UNBUILT_FORMATS = ('ncnn', 'mnn', 'tflite', 'rknn', 'lib')


def parse_formats(raw):
    """逗号串 → 有序去重格式列表；onnx 作为所有 backend 的前置自动排首；未知格式显式报错。"""
    if not raw or not raw.strip():
        return ['onnx']
    items = []
    for token in raw.split(','):
        fmt = token.strip().lower()
        if not fmt:
            continue
        if fmt not in ALL_FORMATS:
            raise ValueError('export_format 含未支持格式 %r（可用 %s）' % (token, ','.join(ALL_FORMATS)))
        if fmt not in items:
            items.append(fmt)
    if 'onnx' in items:
        items.remove('onnx')
    items.insert(0, 'onnx')
    return items


def derive_base(export_model_path):
    """--export_model_path 去掉 .onnx 后的 BASE（其它产物落同目录同前缀）。"""
    if export_model_path.endswith('.onnx'):
        return export_model_path[:-len('.onnx')]
    return export_model_path


def load_registry():
    """backends 注册表（backends 包提供；缺失时为空表——run_backends 对未注册格式显式失败）。"""
    try:
        from backends import BACKENDS
        return dict(BACKENDS)
    except ImportError as e:
        raise RuntimeError('backends 包导入失败（算子目录不完整?）: %s' % e) from e


def run_backends(formats, ctx, registry=None):
    """逐 backend 执行，失败收集不中断。返回 ([(fmt, outputs)], [(fmt, 错误文案)])。"""
    registry = load_registry() if registry is None else registry
    succeeded, failed = [], []
    for fmt in formats:
        if fmt in UNBUILT_FORMATS:
            failed.append((fmt, '本镜像未构建 %s backend（按需档，见 README/build.sh 说明）' % fmt))
            continue
        convert = registry.get(fmt)
        if convert is None:
            failed.append((fmt, 'backend %s 未注册' % fmt))
            continue
        try:
            outputs = convert(ctx) or []
        except Exception as e:  # backend 错误隔离：记录（含 traceback）并继续其它格式
            failed.append((fmt, '%s: %s\n%s' % (type(e).__name__, e, traceback.format_exc())))
            continue
        succeeded.append((fmt, outputs))
    return succeeded, failed


def _bool(value):
    return str(value).lower() in ('true', '1', 'yes')


def main(argv=None, registry=None):
    parser = argparse.ArgumentParser(description='model_convert 模型转换')
    parser.add_argument('--model_type', choices=['yolo', 'torch'], default='torch', help='输入模型类型')
    parser.add_argument('--model_path', required=True, help='待转换模型文件（.pt/.pth）')
    parser.add_argument('--export_model_path', required=True, help='导出 ONNX 完整路径，其它产物落同目录')
    parser.add_argument('--export_format', default='onnx',
                        help='逗号分隔：%s（onnx 自动包含）' % ','.join(ALL_FORMATS))
    parser.add_argument('--arch', default=None, help='torch 架构名，留空自动猜测')
    parser.add_argument('--input_name', default=None, help='ONNX 输入名，逗号分隔，none 自动推断')
    parser.add_argument('--output_name', default=None, help='ONNX 输出名，逗号分隔，none 自动推断')
    parser.add_argument('--do_quantize', default='false', help='生成 INT8 动态量化 ONNX')
    parser.add_argument('--onnx2engine', default='false', help='额外生成 TensorRT engine（需 GPU）')
    parser.add_argument('--rknn_target_platform', default='rk3588', help='rknn 目标平台（按需档）')
    parser.add_argument('--lib_target', default='linux', help='lib 目标（按需档）：linux/windows/both')
    parser.add_argument('--lib_precision', default='fp32', help='lib 精度（按需档）：fp32/fp16')
    parser.add_argument('--lib_name', default='model_inference', help='lib 输出库基础名（按需档）')
    args = parser.parse_args(argv)

    formats = parse_formats(args.export_format)
    if _bool(args.do_quantize) and 'quantize' not in formats:
        formats.insert(1, 'quantize')  # 量化在 onnx 基线之后
    if _bool(args.onnx2engine) and 'engine' not in formats:
        formats.append('engine')

    ctx = SimpleNamespace(**vars(args))
    ctx.base = derive_base(args.export_model_path)
    ctx.do_quantize = _bool(args.do_quantize)
    ctx.onnx2engine = _bool(args.onnx2engine)

    succeeded, failed = run_backends(formats, ctx, registry=registry)
    for fmt, outputs in succeeded:
        print('OK %s → %s' % (fmt, outputs))
    for fmt, error in failed:
        print('FAIL %s: %s' % (fmt, error))
    if failed:
        print('转换存在失败 backend（%d/%d），退出码 2' % (len(failed), len(formats)))
        return 2
    print('全部 %d 个 backend 转换成功' % len(succeeded))
    return 0


if __name__ == '__main__':
    sys.exit(main())
