# -*- coding: utf-8 -*-
"""Apriori 关联规则挖掘（mlxtend，BSD-3，薄封装）

输入 CSV：每行一条交易，--items_col 列保存 --sep 分隔的物品清单。
train 用 TransactionEncoder + mlxtend.apriori + association_rules 挖掘规则；
predict 对每条交易按规则前件匹配输出推荐的后件物品；
evaluate 在测试交易集上重新计算各规则的 support/confidence/lift 均值。
"""
import json

from table_io import ensure_parent, read_table, write_json, write_table


def _validate_thresholds(args):
    if not (0 < args.min_support <= 1):
        raise ValueError('--min_support 必须在 (0, 1] 区间，当前: %s' % args.min_support)
    if not (0 < args.min_confidence <= 1):
        raise ValueError('--min_confidence 必须在 (0, 1] 区间，当前: %s' % args.min_confidence)
    if args.min_lift < 0:
        raise ValueError('--min_lift 不能为负')
    if args.max_len < 0:
        raise ValueError('--max_len 不能为负')
    if not args.sep:
        raise ValueError('--sep 不能为空')


def _read_transactions(path, items_col, sep):
    import pandas as pd
    df = read_table(path)
    if items_col not in df.columns:
        raise ValueError('列不存在: %s（可用列: %s）' % (
            items_col, ','.join(map(str, df.columns))))
    transactions = []
    for idx, raw in enumerate(df[items_col].tolist()):
        if raw is None or (isinstance(raw, float) and pd.isna(raw)):
            raise ValueError('第 %d 行交易为空' % (idx + 2))
        items = [piece.strip() for piece in str(raw).split(sep) if piece.strip()]
        if not items:
            raise ValueError('第 %d 行交易为空' % (idx + 2))
        transactions.append(set(items))
    if not transactions:
        raise ValueError('交易数据为空: %s' % path)
    return df, transactions


def _load_bundle(model_path):
    import joblib
    if not model_path:
        raise ValueError('必须提供 --model_path')
    bundle = joblib.load(model_path)
    for key in ('algorithm', 'items', 'rules'):
        if key not in bundle:
            raise ValueError('模型文件不是 apriori 算子产出的 bundle（缺字段 %s）: %s' % (key, model_path))
    return bundle


def _rules_frame(rules):
    import pandas as pd
    rows = []
    for rule in rules:
        rows.append({
            'antecedents': json.dumps(rule['antecedents'], ensure_ascii=False),
            'consequents': json.dumps(rule['consequents'], ensure_ascii=False),
            'support': rule['support'],
            'confidence': rule['confidence'],
            'lift': rule['lift'],
        })
    return pd.DataFrame(rows, columns=['antecedents', 'consequents', 'support', 'confidence', 'lift'])


def train(args):
    import joblib
    import pandas as pd
    from mlxtend.frequent_patterns import apriori as mlxtend_apriori, association_rules
    from mlxtend.preprocessing import TransactionEncoder
    _validate_thresholds(args)
    if not args.train_data:
        raise ValueError('train 模式必须提供 --train_data')
    if not args.model_path:
        raise ValueError('train 模式必须提供 --model_path')
    _df, transactions = _read_transactions(args.train_data, args.items_col, args.sep)
    encoder = TransactionEncoder()
    encoded = encoder.fit(transactions).transform(transactions)
    basket = pd.DataFrame(encoded, columns=encoder.columns_)
    frequent = mlxtend_apriori(basket, min_support=args.min_support, use_colnames=True,
                               max_len=args.max_len if args.max_len > 0 else None)
    if frequent.empty:
        raise ValueError('未挖掘到满足 --min_support=%s 的频繁项集' % args.min_support)
    rules_df = association_rules(frequent, metric='confidence', min_threshold=args.min_confidence)
    rules_df = rules_df[rules_df['lift'] >= args.min_lift]
    rules = []
    for _, row in rules_df.iterrows():
        rules.append({
            'antecedents': sorted(str(item) for item in row['antecedents']),
            'consequents': sorted(str(item) for item in row['consequents']),
            'support': float(row['support']),
            'confidence': float(row['confidence']),
            'lift': float(row['lift']),
        })
    metrics = {
        'n_transactions': len(transactions),
        'n_items': len(encoder.columns_),
        'n_frequent_itemsets': int(len(frequent)),
        'n_rules': len(rules),
    }
    bundle = {'algorithm': 'apriori', 'items': [str(item) for item in encoder.columns_],
              'rules': rules, 'metrics': metrics}
    ensure_parent(args.model_path)
    joblib.dump(bundle, args.model_path)
    if args.output:
        write_table(_rules_frame(rules), args.output)
    if args.metrics_path:
        write_json(metrics, args.metrics_path)
    return bundle


def predict(args):
    if not args.test_data:
        raise ValueError('predict 模式必须提供 --test_data')
    if not args.output:
        raise ValueError('predict 模式必须提供 --output')
    bundle = _load_bundle(args.model_path)
    df, transactions = _read_transactions(args.test_data, args.items_col, args.sep)
    recommendations = []
    for transaction in transactions:
        selected = set()
        for rule in bundle['rules']:
            if set(rule['antecedents']) <= transaction:
                selected.update(item for item in rule['consequents'] if item not in transaction)
        recommendations.append('|'.join(sorted(selected)))
    result = df.copy()
    result['recommendation'] = recommendations
    write_table(result, args.output)


def evaluate(args):
    if not args.test_data:
        raise ValueError('evaluate 模式必须提供 --test_data')
    if not args.metrics_path:
        raise ValueError('evaluate 模式必须提供 --metrics_path')
    bundle = _load_bundle(args.model_path)
    _df, transactions = _read_transactions(args.test_data, args.items_col, args.sep)
    n = len(transactions)
    supports, confidences, lifts = [], [], []
    for rule in bundle['rules']:
        antecedents = set(rule['antecedents'])
        consequents = set(rule['consequents'])
        antecedent_count = sum(1 for t in transactions if antecedents <= t)
        both_count = sum(1 for t in transactions if antecedents <= t and consequents <= t)
        consequent_count = sum(1 for t in transactions if consequents <= t)
        support = both_count / n
        confidence = both_count / antecedent_count if antecedent_count else 0.0
        lift = confidence / (consequent_count / n) if consequent_count and confidence else 0.0
        supports.append(support)
        confidences.append(confidence)
        lifts.append(lift)
    metrics = {
        'rules': len(bundle['rules']),
        'transactions': n,
        'avg_support': sum(supports) / len(supports) if supports else None,
        'avg_confidence': sum(confidences) / len(confidences) if confidences else None,
        'avg_lift': sum(lifts) / len(lifts) if lifts else None,
    }
    write_json(metrics, args.metrics_path)
    return metrics
