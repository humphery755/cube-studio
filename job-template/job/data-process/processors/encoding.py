"""类别编码算子：one-hot 展开、非数值列处理（hash / 统计编码 / one-hot）"""
import pandas as pd
from sklearn.feature_extraction import FeatureHasher

from processors import register, single_input
from table_io import resolve_columns


@register('one_hot')
def one_hot(args, dfs):
    df = single_input(dfs, 'one_hot')
    if not args.columns or not str(args.columns).strip():
        raise ValueError('one_hot 必须通过 --columns 指定要展开的列')
    columns = resolve_columns(df, args.columns)
    max_categories = 20 if args.max_categories is None else args.max_categories
    for col in columns:
        nunique = df[col].nunique(dropna=True)
        if nunique > max_categories:
            raise ValueError('列 %s 的类别数 %d 超过上限 %d，请先做类别合并或调大 --max_categories' % (
                col, nunique, max_categories))
    expanded = pd.get_dummies(df, columns=columns, drop_first=bool(args.drop_first))
    return {'output.csv': expanded}


@register('objective_process')
def objective_process(args, dfs):
    """非数值型变量处理：hash 哈希编码 / stat 统计编码（频次或目标均值）/ one-hot"""
    df = single_input(dfs, 'objective_process')
    if not args.columns or not str(args.columns).strip():
        raise ValueError('objective_process 必须通过 --columns 指定要处理的列')
    columns = resolve_columns(df, args.columns)
    method = args.method or 'one_hot'

    if method == 'one_hot':
        return one_hot(args, dfs)

    if method == 'hash':
        n_features = 16 if args.n_features is None else args.n_features
        hasher = FeatureHasher(n_features=n_features)
        result = df.drop(columns=columns).copy()
        for col in columns:
            hashed = hasher.transform([{str(col): str(value)} for value in df[col]]).toarray()
            for index in range(n_features):
                result['hash_%s_%d' % (col, index)] = hashed[:, index]
        return {'output.csv': result}

    if method == 'stat':
        stat = args.stat or 'freq'
        data = df.copy()
        for col in columns:
            if stat == 'freq':
                # 频次编码取相对频率（出现次数 / 总行数）
                frequency = data[col].value_counts(dropna=True) / len(data)
                data[col] = data[col].map(frequency).astype(float)
            elif stat == 'mean':
                if not args.label:
                    raise ValueError('stat=mean 需要提供 --label（目标列）')
                if args.label not in data.columns:
                    raise ValueError('目标列不存在: %s' % args.label)
                means = data.groupby(col)[args.label].mean()
                data[col] = data[col].map(means).astype(float)
            else:
                raise ValueError('--stat 只支持 freq/mean，当前: %s' % stat)
        return {'output.csv': data}

    raise ValueError('--method 只支持 one_hot/hash/stat，当前: %s' % method)
