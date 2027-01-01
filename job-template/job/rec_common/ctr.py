"""排序（CTR）与多任务（MTL）模型算子运行时：基于 torch-rechub 的 CTRTrainer / MTLTrainer。"""
import os

import numpy as np
import pandas as pd

from rec_common.args_utils import parse_str_list, split_evenly_ref
from rec_common.dataset_utils import split_train_val_test
from rec_common.io_utils import ensure_dir, read_json, require_dataset, write_json
from rec_common.tabular import (
    build_ctr_features,
    fit_sequence_schema,
    fit_tabular_schema,
    resolve_feature_cols,
    transform_sequence,
    transform_tabular,
)

SCHEMA_FILE = 'schema.json'
CHECKPOINT_FILE = 'model.pth'


def _slice_x(x, indices):
    return {key: value[indices] for key, value in x.items()}


def _check_binary(labels, name):
    unique = set(np.unique(labels).tolist())
    if not unique <= {0, 1}:
        raise ValueError('%s 必须是二分类标签 0/1，当前取值: %s' % (name, sorted(unique)))


def _predict_batches(model, x, device, batch_size):
    """统一的前向推理：返回 numpy 数组。"""
    import torch
    from torch.utils.data import DataLoader
    from torch_rechub.utils.data import PredictDataset

    model.eval()
    loader = DataLoader(PredictDataset(x), batch_size=batch_size, shuffle=False)
    outputs = []
    with torch.no_grad():
        for x_dict in loader:
            x_dict = {key: value.to(device) for key, value in x_dict.items()}
            y_pred = model(x_dict)
            if isinstance(y_pred, tuple):
                y_pred = y_pred[0]
            outputs.append(y_pred.detach().cpu().numpy())
    return np.concatenate(outputs, axis=0)


# --------------------------------------------------------------------------
# 排序（DIN / DeepFM）
# --------------------------------------------------------------------------
def _build_ranking_model(model_name, payload):
    from torch_rechub.basic.features import SequenceFeature, SparseFeature
    from torch_rechub.models.ranking import DIN, DeepFM

    embed_dim = payload['embedding_dim']
    tabular_schema = payload['tabular']
    sparse_features, dense_features = build_ctr_features(tabular_schema, embed_dim)
    params = payload['model_params']
    if model_name == 'deepfm':
        if not sparse_features:
            raise ValueError('DeepFM 需要至少一个稀疏特征列（--sparse_cols 或自动推断的类别列）')
        return DeepFM(
            deep_features=dense_features + sparse_features,
            fm_features=sparse_features,
            mlp_params=params['mlp_params'],
        )
    if model_name == 'din':
        seq_schema = payload.get('sequence')
        if not seq_schema:
            raise ValueError('DIN 模型缺少序列特征 schema（history/target）')
        target_col = payload['target_col']
        history_col = payload['history_col']
        target_features = [SparseFeature(target_col, vocab_size=seq_schema['vocab_size'],
                                         embed_dim=embed_dim, padding_idx=0)]
        history_features = [SequenceFeature(history_col, vocab_size=seq_schema['vocab_size'],
                                            embed_dim=embed_dim, pooling='concat',
                                            shared_with=target_col, padding_idx=0)]
        return DIN(
            features=dense_features + sparse_features,
            history_features=history_features,
            target_features=target_features,
            mlp_params=params['mlp_params'],
            attention_mlp_params=params['attention_mlp_params'],
        )
    raise ValueError('未支持的排序模型: %s' % model_name)


def _prepare_ranking_frame(df, args):
    if args.label not in df.columns:
        raise ValueError('标签列不存在: %s' % args.label)
    y = pd.to_numeric(df[args.label]).to_numpy()
    _check_binary(y, args.label)
    exclude = [args.label]
    if args.model_name == 'din':
        for col in (args.history_col, args.target_col):
            if col not in df.columns:
                raise ValueError('DIN 需要列 %s，当前数据列: %s' % (col, list(df.columns)))
            exclude.append(col)
    sparse_cols, dense_cols = resolve_feature_cols(df, exclude, args.sparse_cols, args.dense_cols)
    if not sparse_cols and not dense_cols:
        raise ValueError('没有可用于训练的普通特征列')
    tabular_schema = fit_tabular_schema(df, sparse_cols, dense_cols)
    x = transform_tabular(df, tabular_schema)
    payload = {
        'family': 'ranking',
        'model_name': args.model_name,
        'embedding_dim': args.embedding_dim,
        'tabular': tabular_schema,
        'sparse_cols': sparse_cols,
        'dense_cols': dense_cols,
        'label': args.label,
        'sequence': None,
        'history_col': None,
        'target_col': None,
        'seq_max_len': None,
    }
    if args.model_name == 'din':
        seq_schema = fit_sequence_schema(df, args.target_col, args.history_col, args.seq_max_len)
        target_arr, history_arr = transform_sequence(df, seq_schema, args.target_col, args.history_col)
        x[args.target_col] = target_arr
        x[args.history_col] = history_arr
        payload['sequence'] = seq_schema
        payload['history_col'] = args.history_col
        payload['target_col'] = args.target_col
        payload['seq_max_len'] = args.seq_max_len
    return x, y.astype(np.float32), payload


def _load_ranking_payload(output_dir):
    payload = read_json(os.path.join(output_dir, SCHEMA_FILE))
    if payload.get('family') != 'ranking':
        raise ValueError('模型目录 %s 不是排序模型产物' % output_dir)
    return payload


def _transform_for_payload(df, payload):
    x = transform_tabular(df, payload['tabular'])
    if payload.get('sequence'):
        target_arr, history_arr = transform_sequence(df, payload['sequence'],
                                                     payload['target_col'], payload['history_col'])
        x[payload['target_col']] = target_arr
        x[payload['history_col']] = history_arr
    return x


def _load_state_dict(model, path, device):
    import torch
    if not os.path.isfile(path):
        raise FileNotFoundError('缺少模型权重: %s' % path)
    state = torch.load(path, map_location=device, weights_only=True)
    model.load_state_dict(state)
    model.to(device)
    return model


def _run_ctr(args, spec):
    import torch
    from torch_rechub.trainers import CTRTrainer
    from torch_rechub.utils.data import DataGenerator

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    path = require_dataset(args.dataset_path, args.mode)
    output_dir = args.output_dir
    ensure_dir(output_dir)
    schema_path = os.path.join(output_dir, SCHEMA_FILE)
    checkpoint_path = os.path.join(output_dir, CHECKPOINT_FILE)
    metrics_path = os.path.join(output_dir, 'metrics.json')

    if args.mode == 'train':
        df = pd.read_csv(path)
        x, y, payload = _prepare_ranking_frame(df, args)
        model_params = spec.build_model_params(args)
        payload['model_params'] = model_params
        model = _build_ranking_model(args.model_name, payload)
        train_idx, val_idx, test_idx = split_train_val_test(len(df), args.test_size, args.seed)
        generator = DataGenerator(_slice_x(x, train_idx), y[train_idx])
        train_loader, val_loader, test_loader = generator.generate_dataloader(
            x_val=_slice_x(x, val_idx), y_val=y[val_idx],
            x_test=_slice_x(x, test_idx), y_test=y[test_idx],
            batch_size=args.batch_size, num_workers=0)
        trainer = CTRTrainer(
            model,
            optimizer_params={'lr': args.learning_rate, 'weight_decay': args.weight_decay},
            n_epoch=args.epochs,
            earlystop_patience=args.patience,
            device=args.device,
            model_path=output_dir,
        )
        trainer.fit(train_loader, val_loader)
        test_pred = _predict_batches(model, _slice_x(x, test_idx), args.device, args.batch_size)
        from sklearn.metrics import roc_auc_score
        metrics = {
            'model': args.model_name,
            'test_auc': float(roc_auc_score(y[test_idx], test_pred)),
            'train_samples': len(train_idx),
            'val_samples': len(val_idx),
            'test_samples': len(test_idx),
        }
        write_json(schema_path, payload)
        write_json(metrics_path, metrics)
        return metrics

    if not os.path.isfile(schema_path):
        raise FileNotFoundError('训练产物缺失，请先执行 train 模式: %s' % schema_path)
    payload = _load_ranking_payload(output_dir)
    df = pd.read_csv(path)
    x = _transform_for_payload(df, payload)
    model = _build_ranking_model(payload['model_name'], payload)
    _load_state_dict(model, checkpoint_path, args.device)
    preds = _predict_batches(model, x, args.device, args.batch_size)

    if args.mode == 'evaluate':
        label = payload['label']
        if label not in df.columns:
            raise ValueError('evaluate 模式需要数据包含标签列: %s' % label)
        y_true = pd.to_numeric(df[label]).to_numpy()
        _check_binary(y_true, label)
        from sklearn.metrics import log_loss, roc_auc_score
        metrics = {
            'model': payload['model_name'],
            'auc': float(roc_auc_score(y_true, preds)),
            'logloss': float(log_loss(y_true, np.clip(preds, 1e-7, 1 - 1e-7))),
            'samples': int(len(df)),
        }
        write_json(metrics_path, metrics)
        return metrics

    result = df.copy()
    result['prediction'] = preds
    out_csv = os.path.join(output_dir, 'predictions.csv')
    result.to_csv(out_csv, index=False)
    return {'predictions': out_csv, 'rows': int(len(result))}


# --------------------------------------------------------------------------
# 多任务（MMOE / PLE / ESMM）
# --------------------------------------------------------------------------
def _resolve_task_types(args, n_task):
    raw_types = parse_str_list(args.task_types)
    if not raw_types:
        return ['classification'] * n_task
    if len(raw_types) != n_task:
        raise ValueError('--task_types 数量(%d)必须与 --label_cols 数量(%d)一致' % (len(raw_types), n_task))
    for task_type in raw_types:
        if task_type not in ('classification', 'regression'):
            raise ValueError('--task_types 仅支持 classification/regression，当前: %s' % task_type)
    return raw_types


def _resolve_esmm_cols(args, sparse_cols):
    user_cols = parse_str_list(args.user_cols)
    item_cols = parse_str_list(args.item_cols)
    if not user_cols and not item_cols:
        if len(sparse_cols) < 2:
            raise ValueError('ESMM 需要至少两个稀疏特征列以切分 user/item 两侧')
        user_cols, item_cols = split_evenly_ref(sparse_cols, 2)
    elif not user_cols:
        user_cols = [col for col in sparse_cols if col not in set(item_cols)]
    elif not item_cols:
        item_cols = [col for col in sparse_cols if col not in set(user_cols)]
    for cols, name in ((user_cols, '--user_cols'), (item_cols, '--item_cols')):
        if not cols:
            raise ValueError('ESMM %s 不能为空' % name)
        unknown = [col for col in cols if col not in sparse_cols]
        if unknown:
            raise ValueError('ESMM %s 包含非稀疏特征列: %s' % (name, ','.join(unknown)))
    overlap = set(user_cols) & set(item_cols)
    if overlap:
        raise ValueError('ESMM --user_cols 与 --item_cols 重复: %s' % ','.join(sorted(overlap)))
    uncovered = set(sparse_cols) - set(user_cols) - set(item_cols)
    if uncovered:
        raise ValueError('ESMM 稀疏特征未分配 user/item 侧: %s' % ','.join(sorted(uncovered)))
    return user_cols, item_cols


def _build_multitask_model(model_name, payload):
    from torch_rechub.basic.features import SparseFeature
    from torch_rechub.models.multi_task import ESMM, MMOE, PLE
    from rec_common.tabular import build_ctr_features

    embed_dim = payload['embedding_dim']
    params = payload['model_params']
    task_types = payload['task_types']
    if model_name == 'esmm':
        sparse_features = {}
        for col in payload['sparse_cols']:
            vocab_size = payload['tabular']['sparse'][col]['vocab_size']
            sparse_features[col] = SparseFeature(col, vocab_size=vocab_size, embed_dim=embed_dim)
        user_features = [sparse_features[col] for col in payload['user_cols']]
        item_features = [sparse_features[col] for col in payload['item_cols']]
        return ESMM(user_features=user_features, item_features=item_features,
                    cvr_params=params['cvr_params'], ctr_params=params['ctr_params'])
    sparse_features, dense_features = build_ctr_features(payload['tabular'], embed_dim)
    features = sparse_features + dense_features
    if model_name == 'mmoe':
        return MMOE(features=features, task_types=task_types, n_expert=params['n_expert'],
                    expert_params=params['expert_params'], tower_params_list=params['tower_params_list'])
    if model_name == 'ple':
        return PLE(features=features, task_types=task_types, n_level=params['n_level'],
                   n_expert_specific=params['n_expert_specific'], n_expert_shared=params['n_expert_shared'],
                   expert_params=params['expert_params'], tower_params_list=params['tower_params_list'])
    raise ValueError('未支持的多任务模型: %s' % model_name)


def _prepare_multitask_frame(df, args):
    label_cols = parse_str_list(args.label_cols)
    if not label_cols:
        raise ValueError('必须提供 --label_cols（逗号分隔的多任务标签列）')
    for col in label_cols:
        if col not in df.columns:
            raise ValueError('多任务标签列不存在: %s' % col)
    n_task = len(label_cols)
    task_types = _resolve_task_types(args, n_task)
    if args.model_name == 'esmm' and n_task != 3:
        raise ValueError('ESMM 需要 3 个标签列（依次为 cvr/ctr/ctcvr），当前: %d' % n_task)
    y_columns = []
    for col, task_type in zip(label_cols, task_types):
        values = pd.to_numeric(df[col]).to_numpy()
        if task_type == 'classification':
            _check_binary(values, col)
            y_columns.append(values.astype(np.float32))
        else:
            y_columns.append(values.astype(np.float32))
    y = np.stack(y_columns, axis=1)
    sparse_cols, dense_cols = resolve_feature_cols(df, label_cols, args.sparse_cols, args.dense_cols)
    if not sparse_cols and not dense_cols:
        raise ValueError('没有可用于训练的特征列')
    if args.model_name == 'esmm' and dense_cols:
        raise ValueError('ESMM 仅支持稀疏特征，检测到稠密特征列: %s' % ','.join(dense_cols))
    user_cols, item_cols = [], []
    if args.model_name == 'esmm':
        user_cols, item_cols = _resolve_esmm_cols(args, sparse_cols)
    tabular_schema = fit_tabular_schema(df, sparse_cols, dense_cols)
    x = transform_tabular(df, tabular_schema)
    payload = {
        'family': 'multi_task',
        'model_name': args.model_name,
        'embedding_dim': args.embedding_dim,
        'tabular': tabular_schema,
        'sparse_cols': sparse_cols,
        'dense_cols': dense_cols,
        'label_cols': label_cols,
        'task_types': task_types,
        'user_cols': user_cols,
        'item_cols': item_cols,
    }
    return x, y, payload


def _load_multitask_payload(output_dir):
    payload = read_json(os.path.join(output_dir, SCHEMA_FILE))
    if payload.get('family') != 'multi_task':
        raise ValueError('模型目录 %s 不是多任务模型产物' % output_dir)
    return payload


def _run_multitask(args, spec):
    import torch
    from sklearn.metrics import mean_squared_error, roc_auc_score
    from torch_rechub.trainers import MTLTrainer
    from torch_rechub.utils.data import DataGenerator

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    path = require_dataset(args.dataset_path, args.mode)
    output_dir = args.output_dir
    ensure_dir(output_dir)
    schema_path = os.path.join(output_dir, SCHEMA_FILE)
    metrics_path = os.path.join(output_dir, 'metrics.json')

    if args.mode == 'train':
        df = pd.read_csv(path)
        x, y, payload = _prepare_multitask_frame(df, args)
        model_params = spec.build_model_params(args)
        payload['model_params'] = model_params
        model = _build_multitask_model(args.model_name, payload)
        task_types = payload['task_types']
        checkpoint = 'model_base_%d.pth' % args.seed
        payload['checkpoint'] = checkpoint
        train_idx, val_idx, test_idx = split_train_val_test(len(df), args.test_size, args.seed)
        generator = DataGenerator(_slice_x(x, train_idx), y[train_idx])
        train_loader, val_loader, test_loader = generator.generate_dataloader(
            x_val=_slice_x(x, val_idx), y_val=y[val_idx],
            x_test=_slice_x(x, test_idx), y_test=y[test_idx],
            batch_size=args.batch_size, num_workers=0)
        earlystop_mode = 'max' if task_types[0] == 'classification' else 'min'
        trainer = MTLTrainer(
            model,
            task_types=task_types,
            optimizer_params={'lr': args.learning_rate, 'weight_decay': args.weight_decay},
            n_epoch=args.epochs,
            earlystop_patience=args.patience,
            device=args.device,
            model_path=output_dir,
            earlystop_mode=earlystop_mode,
        )
        trainer.fit(train_loader, val_loader, mode='base', seed=args.seed)
        test_preds = _predict_batches(model, _slice_x(x, test_idx), args.device, args.batch_size)
        metrics = {'model': args.model_name}
        for index, (label_col, task_type) in enumerate(zip(payload['label_cols'], task_types)):
            if task_type == 'classification':
                metrics[label_col] = float(roc_auc_score(y[test_idx, index], test_preds[:, index]))
            else:
                metrics[label_col] = float(mean_squared_error(y[test_idx, index], test_preds[:, index]))
        metrics['samples'] = int(len(df))
        write_json(schema_path, payload)
        write_json(metrics_path, metrics)
        return metrics

    if not os.path.isfile(schema_path):
        raise FileNotFoundError('训练产物缺失，请先执行 train 模式: %s' % schema_path)
    payload = _load_multitask_payload(output_dir)
    df = pd.read_csv(path)
    x = transform_tabular(df, payload['tabular'])
    model = _build_multitask_model(payload['model_name'], payload)
    checkpoint_path = os.path.join(output_dir, payload.get('checkpoint', 'model_base_0.pth'))
    _load_state_dict(model, checkpoint_path, args.device)
    preds = _predict_batches(model, x, args.device, args.batch_size)

    if args.mode == 'evaluate':
        metrics = {'model': payload['model_name']}
        for index, (label_col, task_type) in enumerate(zip(payload['label_cols'], payload['task_types'])):
            if label_col not in df.columns:
                raise ValueError('evaluate 模式需要数据包含标签列: %s' % label_col)
            y_true = pd.to_numeric(df[label_col]).to_numpy()
            if task_type == 'classification':
                _check_binary(y_true, label_col)
                metrics[label_col] = float(roc_auc_score(y_true, preds[:, index]))
            else:
                metrics[label_col] = float(mean_squared_error(y_true, preds[:, index]))
        metrics['samples'] = int(len(df))
        write_json(metrics_path, metrics)
        return metrics

    result = df.copy()
    for index, label_col in enumerate(payload['label_cols']):
        result['pred_' + label_col] = preds[:, index]
    out_csv = os.path.join(output_dir, 'predictions.csv')
    result.to_csv(out_csv, index=False)
    return {'predictions': out_csv, 'rows': int(len(result))}


def run_ctr(args, spec):
    return _run_ctr(args, spec)


def run_multitask(args, spec):
    return _run_multitask(args, spec)
