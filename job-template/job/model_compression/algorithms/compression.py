# -*- coding: utf-8 -*-
"""模型压缩（PyTorch，BSD-3，薄封装）

输入模型约定：torch.save(model, path) 保存的 nn.Module（TorchScript 不支持参数化剪枝/
动态量化，加载时显式报错）。
- prune：对目标层做 L1 幅度非结构化剪枝（torch.nn.utils.prune.l1_unstructured），
  随后 prune.remove 固化掩码为 0 权重。
- quantize：torch.ao.quantization.quantize_dynamic(nn.Linear -> qint8)。
"""
from table_io import ensure_parent, read_table, resolve_columns, write_json, write_table


def _load_model(path):
    import os

    import torch
    if not path:
        raise ValueError('必须提供 --model_path')
    if not os.path.isfile(path):
        raise FileNotFoundError('模型文件不存在: %s' % path)
    module = torch.load(path, map_location='cpu', weights_only=False)
    if not isinstance(module, torch.nn.Module):
        raise ValueError('模型文件不是 torch.save 保存的 nn.Module（TorchScript 不支持压缩）: %s' % path)
    return module


def _target_modules(model, layers):
    import torch
    if layers == 'linear':
        targets = [m for m in model.modules() if isinstance(m, torch.nn.Linear)]
    elif layers == 'all':
        targets = [m for m in model.modules() if isinstance(m, (torch.nn.Linear, torch.nn.Conv2d))]
    else:
        raise ValueError('不支持的 --layers: %s（linear/all）' % layers)
    if not targets:
        raise ValueError('模型中没有匹配 --layers=%s 的可剪枝层' % layers)
    return targets


def _sparsity(model):
    total = 0
    zeros = 0
    for param in model.parameters():
        total += int(param.numel())
        zeros += int((param == 0).sum().item())
    return {'params': total, 'zeros': zeros,
            'sparsity': (zeros / total) if total else 0.0}


def _feature_matrix(df, features):
    import numpy as np
    if features and str(features).strip():
        columns = resolve_columns(df, features)
        bad = [c for c in columns if df[c].dtype.kind not in 'iuf']
        if bad:
            raise ValueError('模型输入需要数值特征列，以下列非数值: %s' % ','.join(map(str, bad)))
    else:
        columns = resolve_columns(df, None, numeric_only=True)
    if not columns:
        raise ValueError('没有可用的数值特征列')
    data = df[columns].to_numpy(dtype=np.float32)
    if data.size == 0:
        raise ValueError('输入数据为空')
    if not np.all(np.isfinite(data)):
        raise ValueError('输入数据含缺失或非有限值')
    return data, columns


def _run(model, data):
    import torch
    model.eval()
    with torch.no_grad():
        output = model(torch.tensor(data, dtype=torch.float32))
    if isinstance(output, (tuple, list)):
        output = output[0]
    return output.detach().cpu().numpy()


def train(args):
    import torch
    if not args.model_path:
        raise ValueError('train 模式必须提供 --model_path')
    if not args.save_path:
        raise ValueError('train 模式必须提供 --save_path')
    if args.algorithm == 'prune':
        if not (0.0 < args.amount < 1.0):
            raise ValueError('--amount 必须在 (0, 1) 区间，当前: %s' % args.amount)
        import torch.nn.utils.prune as prune
        model = _load_model(args.model_path)
        targets = _target_modules(model, args.layers)
        for module in targets:
            prune.l1_unstructured(module, name='weight', amount=args.amount)
            prune.remove(module, 'weight')
        metrics = _sparsity(model)
        metrics.update({'algorithm': 'prune', 'amount': float(args.amount), 'pruned_layers': len(targets)})
        payload = model
    elif args.algorithm == 'quantize':
        model = _load_model(args.model_path)
        base = _sparsity(model)
        quantized = torch.ao.quantization.quantize_dynamic(model, {torch.nn.Linear}, dtype=torch.qint8)
        metrics = {'algorithm': 'quantize', 'params': base['params'],
                   'zeros': base['zeros'], 'sparsity': base['sparsity'],
                   'quantized_dtype': 'qint8'}
        payload = quantized
    else:
        raise ValueError('未知算法: %s（已注册: prune/quantize）' % args.algorithm)
    ensure_parent(args.save_path)
    torch.save(payload, args.save_path)
    if args.metrics_path:
        write_json(metrics, args.metrics_path)
    return metrics


def predict(args):
    if not args.test_data:
        raise ValueError('predict 模式必须提供 --test_data')
    if not args.output:
        raise ValueError('predict 模式必须提供 --output')
    model = _load_model(args.model_path)
    df = read_table(args.test_data)
    data, _columns = _feature_matrix(df, args.features)
    output = _run(model, data)
    result = df.copy()
    if output.ndim == 2:
        result['prediction'] = output.argmax(axis=1).astype(int).tolist()
    else:
        result['prediction'] = output.reshape(-1).tolist()
    write_table(result, args.output)


def evaluate(args):
    import numpy as np
    if not args.test_data:
        raise ValueError('evaluate 模式必须提供 --test_data')
    if not args.metrics_path:
        raise ValueError('evaluate 模式必须提供 --metrics_path')
    if not args.save_path:
        raise ValueError('evaluate 模式必须提供 --save_path（压缩后模型路径）')
    original = _load_model(args.model_path)
    compressed = _load_model(args.save_path)
    df = read_table(args.test_data)
    data, _columns = _feature_matrix(df, args.features)
    original_output = _run(original, data)
    compressed_output = _run(compressed, data)
    if original_output.shape != compressed_output.shape:
        raise ValueError('压缩前后模型输出形状不一致: %s vs %s' % (
            original_output.shape, compressed_output.shape))
    diff = np.abs(original_output.astype(np.float64) - compressed_output.astype(np.float64))
    metrics = {
        'algorithm': args.algorithm,
        'rows': int(len(data)),
        'mean_abs_diff': float(diff.mean()),
        'max_abs_diff': float(diff.max()),
    }
    if original_output.ndim == 2:
        metrics['prediction_agreement'] = float(np.mean(
            original_output.argmax(axis=1) == compressed_output.argmax(axis=1)))
    if args.algorithm == 'prune':
        metrics.update(_sparsity(compressed))
    write_json(metrics, args.metrics_path)
    return metrics
