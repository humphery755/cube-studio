"""召回/匹配（ComiRec / MIND / YouTubeDNN / DSSM 双塔）模型运行时，基于 torch-rechub。"""
import os

import numpy as np
import pandas as pd

from rec_common.args_utils import parse_history
from rec_common.dataset_utils import split_train_test
from rec_common.io_utils import ensure_dir, read_json, require_dataset, write_json
from rec_common.sample_utils import sample_negatives

SCHEMA_FILE = 'schema.json'
CHECKPOINT_FILE = 'model.pth'


def _build_id_classes(values):
    """把原始 id 值统一转字符串后排序去重，编码从 1 开始（0 保留给 padding/未知）。"""
    return sorted({str(value) for value in values})


def _encode_ids(values, classes):
    mapping = {token: index + 1 for index, token in enumerate(classes)}
    return np.array([mapping.get(str(value), 0) for value in values], dtype=np.int64)


def _encode_history_column(df, history_col, item_classes, seq_max_len):
    mapping = {token: index + 1 for index, token in enumerate(item_classes)}
    padded = np.zeros((len(df), seq_max_len), dtype=np.int64)
    for row_index, raw in enumerate(df[history_col]):
        encoded = [mapping.get(str(value), 0) for value in parse_history(raw)]
        encoded = encoded[-seq_max_len:] if len(encoded) > seq_max_len else encoded
        padded[row_index, :len(encoded)] = encoded
    return padded


def _fit_matching_schema(df, args, use_history):
    item_values = list(df[args.item_id_col])
    if use_history:
        for raw in df[args.history_col]:
            item_values.extend(parse_history(raw))
    user_classes = _build_id_classes(df[args.user_id_col])
    item_classes = _build_id_classes(item_values)
    return {
        'family': 'matching',
        'model_name': args.model_name,
        'embedding_dim': args.embedding_dim,
        'user_id_col': args.user_id_col,
        'item_id_col': args.item_id_col,
        'history_col': args.history_col if use_history else None,
        'use_history': bool(use_history),
        'seq_max_len': int(args.seq_max_len),
        'user_classes': user_classes,
        'item_classes': item_classes,
        'match_mode': args.match_mode,
        'in_batch_neg': bool(args.in_batch_neg),
        'num_negatives': int(args.num_negatives),
    }


def _transform_matching(df, payload):
    user_enc = _encode_ids(df[payload['user_id_col']], payload['user_classes'])
    item_enc = _encode_ids(df[payload['item_id_col']], payload['item_classes'])
    history_enc = None
    if payload['use_history']:
        history_enc = _encode_history_column(df, payload['history_col'], payload['item_classes'], payload['seq_max_len'])
    return user_enc, item_enc, history_enc


def _load_state_dict(model, path, device):
    import torch
    if not os.path.isfile(path):
        raise FileNotFoundError('缺少模型权重: %s' % path)
    model.load_state_dict(torch.load(path, map_location=device, weights_only=True))
    model.to(device)
    return model


def _build_matching_model(model_name, payload):
    from torch_rechub.basic.features import SequenceFeature, SparseFeature
    from torch_rechub.models.matching import DSSM, MIND, ComirecDR, ComirecSA, YoutubeDNN

    embed_dim = payload['embedding_dim']
    item_vocab = len(payload['item_classes']) + 1
    user_vocab = len(payload['user_classes']) + 1
    item_id_col = payload['item_id_col']
    history_col = payload['history_col']
    params = payload['model_params']
    user_features = [SparseFeature(payload['user_id_col'], vocab_size=user_vocab, embed_dim=embed_dim)]
    item_features = [SparseFeature(item_id_col, vocab_size=item_vocab, embed_dim=embed_dim, padding_idx=0)]
    neg_item_feature = [SequenceFeature('neg_items', vocab_size=item_vocab, embed_dim=embed_dim,
                                        pooling='concat', shared_with=item_id_col, padding_idx=0)]

    if model_name == 'comirec':
        history_features = [SequenceFeature(history_col, vocab_size=item_vocab, embed_dim=embed_dim,
                                            pooling='concat', shared_with=item_id_col, padding_idx=0)]
        if params['variant'] == 'dr':
            return ComirecDR(user_features, history_features, item_features, neg_item_feature,
                             max_length=params['max_length'], temperature=params['temperature'],
                             interest_num=params['interest_num'])
        return ComirecSA(user_features, history_features, item_features, neg_item_feature,
                         temperature=params['temperature'], interest_num=params['interest_num'])
    if model_name == 'mind':
        history_features = [SequenceFeature(history_col, vocab_size=item_vocab, embed_dim=embed_dim,
                                            pooling='concat', shared_with=item_id_col, padding_idx=0)]
        return MIND(user_features, history_features, item_features, neg_item_feature,
                    max_length=params['max_length'], temperature=params['temperature'],
                    interest_num=params['interest_num'], dynamic_interest=params['dynamic_interest'])
    if model_name == 'youtube':
        history_features = [SequenceFeature(history_col, vocab_size=item_vocab, embed_dim=embed_dim,
                                            pooling='mean', shared_with=item_id_col, padding_idx=0)]
        return YoutubeDNN(user_features + history_features, item_features, neg_item_feature,
                          user_params=params['user_params'], temperature=params['temperature'])
    if model_name == 'dtower':
        features = list(user_features)
        if payload['use_history']:
            features.append(SequenceFeature(history_col, vocab_size=item_vocab, embed_dim=embed_dim,
                                            pooling='mean', shared_with=item_id_col, padding_idx=0))
        return DSSM(features, item_features, user_params=params['user_params'],
                    item_params=params['item_params'], temperature=params['temperature'])
    raise ValueError('未支持的召回模型: %s' % model_name)


def _make_train_loader(x_train, y_train, batch_size):
    from torch.utils.data import DataLoader
    from torch_rechub.utils.data import TorchDataset

    return DataLoader(TorchDataset(x_train, y_train), batch_size=batch_size, shuffle=True, num_workers=0)


def _infer_embedding(model, mode, x, output_dir, device, batch_size):
    """按模式抽取用户/物品向量；emb 形状可能为 [B, D] 或 [B, K, D]（多兴趣）。"""
    import torch
    from torch.utils.data import DataLoader
    from torch_rechub.utils.data import PredictDataset

    _load_state_dict(model, os.path.join(output_dir, CHECKPOINT_FILE), device)
    model.eval()
    model.mode = mode
    outputs = []
    try:
        with torch.no_grad():
            loader = DataLoader(PredictDataset(x), batch_size=batch_size, shuffle=False)
            for x_dict in loader:
                x_dict = {key: value.to(device) for key, value in x_dict.items()}
                outputs.append(model(x_dict).detach().cpu().numpy())
    finally:
        model.mode = None
    return np.concatenate(outputs, axis=0)


def _user_query_dict(user_enc, history_enc, payload):
    query = {payload['user_id_col']: user_enc}
    if payload['use_history']:
        query[payload['history_col']] = history_enc
    return query


def _item_query_dict(payload):
    vocab_size = len(payload['item_classes']) + 1
    return {payload['item_id_col']: np.arange(1, vocab_size, dtype=np.int64)}


def _retrieval_metrics(user_emb, item_emb, positive_item_ids, top_k):
    """计算 HitRate@K 与 MRR：正样本列为 positive_item_ids-1。"""
    if user_emb.ndim == 3:
        scores = np.einsum('nkd,md->nkm', user_emb, item_emb).max(axis=1)
    elif user_emb.ndim == 2:
        scores = user_emb @ item_emb.T
    else:
        raise ValueError('用户向量维度不符合预期: %s' % (user_emb.shape,))
    rankings = np.argsort(-scores, axis=1)
    top = rankings[:, :top_k]
    positive_cols = positive_item_ids.astype(np.int64) - 1
    if np.any(positive_cols < 0) or np.any(positive_cols >= item_emb.shape[0]):
        raise ValueError('评估数据包含训练词表之外的 item（或正样本编码为 0）')
    hits, reciprocal = [], []
    for row in range(scores.shape[0]):
        matches = np.where(top[row] == positive_cols[row])[0]
        if len(matches) == 0:
            hits.append(0.0)
            reciprocal.append(0.0)
        else:
            hits.append(1.0)
            reciprocal.append(1.0 / float(matches[0] + 1))
    return {
        'hit_rate_at_k': float(np.mean(hits)),
        'mrr': float(np.mean(reciprocal)),
        'top_k': int(top_k),
        'samples': int(scores.shape[0]),
    }


def _evaluate_retrieval(model, payload, user_enc, item_enc, history_enc, output_dir, device, batch_size, top_k):
    user_emb = _infer_embedding(model, 'user', _user_query_dict(user_enc, history_enc, payload),
                                output_dir, device, batch_size)
    item_emb = _infer_embedding(model, 'item', _item_query_dict(payload), output_dir, device, batch_size)
    metrics = _retrieval_metrics(user_emb, item_emb, item_enc, top_k)
    metrics['model'] = payload['model_name']
    return metrics, user_emb, item_emb


def _run_matching(args, spec):
    import torch
    from torch_rechub.trainers import MatchTrainer

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    path = require_dataset(args.dataset_path, args.mode)
    output_dir = args.output_dir
    ensure_dir(output_dir)
    schema_path = os.path.join(output_dir, SCHEMA_FILE)
    metrics_path = os.path.join(output_dir, 'metrics.json')

    if args.mode == 'train':
        df = pd.read_csv(path)
        for col in (args.user_id_col, args.item_id_col):
            if col not in df.columns:
                raise ValueError('召回训练需要列 %s，当前数据列: %s' % (col, list(df.columns)))
        use_history = not (args.model_name == 'dtower' and args.without_history)
        if use_history and args.history_col not in df.columns:
            raise ValueError('召回训练需要历史序列列 %s，当前数据列: %s' % (args.history_col, list(df.columns)))
        payload = _fit_matching_schema(df, args, use_history)
        payload['model_params'] = spec.build_model_params(args)
        user_enc, item_enc, history_enc = _transform_matching(df, payload)
        if len(payload['item_classes']) < 2:
            raise ValueError('物品词表至少需要 2 个 item 才能训练召回模型')
        train_idx, test_idx = split_train_test(len(df), args.test_size, args.seed)
        vocab_size = len(payload['item_classes']) + 1
        if args.in_batch_neg:
            x_train = {args.user_id_col: user_enc[train_idx], args.item_id_col: item_enc[train_idx]}
            if use_history:
                x_train[args.history_col] = history_enc[train_idx]
            y_train = item_enc[train_idx].astype(np.int64)
        elif args.match_mode == 'pointwise':
            negatives = np.array(sample_negatives(item_enc[train_idx], vocab_size,
                                                  args.num_negatives, args.seed), dtype=np.int64)
            total = 1 + args.num_negatives
            x_train = {
                args.user_id_col: np.repeat(user_enc[train_idx], total),
                args.item_id_col: np.concatenate(
                    [item_enc[train_idx][:, None], negatives], axis=1).reshape(-1),
            }
            if use_history:
                x_train[args.history_col] = np.repeat(history_enc[train_idx], total, axis=0)
            labels = np.zeros((len(train_idx), total), dtype=np.float32)
            labels[:, 0] = 1.0
            y_train = labels.reshape(-1)
        else:
            negatives = np.array(sample_negatives(item_enc[train_idx], vocab_size,
                                                  args.num_negatives, args.seed), dtype=np.int64)
            x_train = {
                args.user_id_col: user_enc[train_idx],
                args.item_id_col: item_enc[train_idx],
                'neg_items': negatives,
            }
            if use_history:
                x_train[args.history_col] = history_enc[train_idx]
            # list-wise 交叉熵目标：第 0 列为正样本
            y_train = np.zeros(len(train_idx), dtype=np.int64)
        model = _build_matching_model(args.model_name, payload)
        match_mode = 0 if args.match_mode == 'pointwise' else 2
        trainer = MatchTrainer(
            model,
            mode=match_mode,
            in_batch_neg=bool(args.in_batch_neg),
            optimizer_params={'lr': args.learning_rate, 'weight_decay': args.weight_decay},
            n_epoch=args.epochs,
            earlystop_patience=args.patience,
            device=args.device,
            model_path=output_dir,
        )
        trainer.fit(_make_train_loader(x_train, y_train, args.batch_size))
        write_json(schema_path, payload)
        metrics, _, _ = _evaluate_retrieval(
            model, payload, user_enc[test_idx], item_enc[test_idx],
            history_enc[test_idx] if use_history else None,
            output_dir, args.device, args.batch_size, args.top_k)
        write_json(metrics_path, metrics)
        return metrics

    if not os.path.isfile(schema_path):
        raise FileNotFoundError('训练产物缺失，请先执行 train 模式: %s' % schema_path)
    payload = read_json(os.path.join(output_dir, SCHEMA_FILE))
    if payload.get('family') != 'matching':
        raise ValueError('模型目录 %s 不是召回模型产物' % output_dir)
    df = pd.read_csv(path)
    user_enc, item_enc, history_enc = _transform_matching(df, payload)
    model = _build_matching_model(payload['model_name'], payload)

    if args.mode == 'evaluate':
        metrics, _, _ = _evaluate_retrieval(
            model, payload, user_enc, item_enc, history_enc,
            output_dir, args.device, args.batch_size, args.top_k)
        write_json(metrics_path, metrics)
        return metrics

    user_emb = _infer_embedding(model, 'user', _user_query_dict(user_enc, history_enc, payload),
                                output_dir, args.device, args.batch_size)
    item_emb = _infer_embedding(model, 'item', _item_query_dict(payload),
                                output_dir, args.device, args.batch_size)
    if user_emb.ndim == 3:
        scores = np.einsum('nkd,md->nkm', user_emb, item_emb).max(axis=1)
    else:
        scores = user_emb @ item_emb.T
    top_k = min(args.top_k, item_emb.shape[0])
    rankings = np.argsort(-scores, axis=1)[:, :top_k]
    item_ids = payload['item_classes']
    records = []
    for row_index in range(len(df)):
        original_user = df[payload['user_id_col']].iloc[row_index]
        for rank, col in enumerate(rankings[row_index], start=1):
            records.append({
                'user_id': original_user,
                'rank': rank,
                'item_id': item_ids[col],
                'score': float(scores[row_index, col]),
            })
    out_csv = os.path.join(output_dir, 'predictions.csv')
    pd.DataFrame(records).to_csv(out_csv, index=False)
    return {'predictions': out_csv, 'rows': len(records)}


def run_matching(args, spec):
    return _run_matching(args, spec)
