"""表格整形算子：合并/联接、执行 SQL、排序、索引处理、数据拆分、采样"""
import sqlite3

import pandas as pd
from sklearn.model_selection import train_test_split
from sklearn.utils import resample

from processors import register, single_input
from table_io import resolve_columns


@register('union_join_data')
def union_join_data(args, dfs):
    """union：多表按行拼接；join：两表按键联接"""
    mode = args.mode or 'union'
    if mode == 'union':
        if len(dfs) < 2:
            raise ValueError('union 需要至少两个输入文件，当前收到 %d 个' % len(dfs))
        return {'output.csv': pd.concat(dfs, ignore_index=True)}
    if mode == 'join':
        if len(dfs) != 2:
            raise ValueError('join 需要恰好两个输入文件，当前收到 %d 个' % len(dfs))
        if not args.on:
            raise ValueError('join 模式必须提供 --on（联接键列，逗号分隔）')
        left, right = dfs
        on = [c.strip() for c in str(args.on).split(',') if c.strip()]
        for col in on:
            if col not in left.columns or col not in right.columns:
                raise ValueError('联接键列 %s 必须同时存在于两个输入表中' % col)
        merged = left.merge(right, on=on, how=args.how or 'inner')
        return {'output.csv': merged}
    raise ValueError('--mode 只支持 union/join，当前: %s' % mode)


@register('run_sql')
def run_sql(args, dfs):
    """在内存 sqlite 上对输入表执行 SQL（表名按输入顺序为 t1、t2…）"""
    if not args.sql or not str(args.sql).strip():
        raise ValueError('run_sql 必须提供 --sql')
    conn = sqlite3.connect(':memory:')
    try:
        for index, df in enumerate(dfs, start=1):
            df.to_sql('t%d' % index, conn, index=False, if_exists='replace')
        try:
            result = pd.read_sql_query(str(args.sql), conn)
        except (sqlite3.Error, pd.errors.DatabaseError) as e:
            raise ValueError('SQL 执行失败: %s（表名：t1..t%d）' % (e, len(dfs))) from e
    finally:
        conn.close()
    return {'output.csv': result}


@register('sort')
def sort(args, dfs):
    df = single_input(dfs, 'sort')
    if not args.by:
        raise ValueError('sort 必须提供 --by（排序列，逗号分隔）')
    by = resolve_columns(df, args.by)
    na_position = args.na_position or 'last'
    if na_position not in ('first', 'last'):
        raise ValueError('--na_position 只支持 first/last，当前: %s' % na_position)
    return {'output.csv': df.sort_values(by=by, ascending=bool(args.ascending), na_position=na_position)}


@register('index_process')
def index_process(args, dfs):
    df = single_input(dfs, 'index_process')
    operation = args.operation or 'add_index'
    name = args.name or 'index'
    if operation == 'add_index':
        # 重置为 0..n-1 顺序索引并命名
        return {'output.csv': df.reset_index(drop=True).rename_axis(name)}
    if operation == 'index_to_column':
        reset = df.reset_index()
        old_name = 'index' if 'index' in reset.columns else reset.columns[0]
        return {'output.csv': reset.rename(columns={old_name: name})}
    if operation == 'rename_index':
        result = df.copy()
        result.index.name = name
        return {'output.csv': result}
    raise ValueError('--operation 只支持 add_index/index_to_column/rename_index，当前: %s' % operation)


@register('data_split')
def data_split(args, dfs):
    """列内拆分 / 列间选择 / 行间拆分（train、test 两个输出）/ SVD 分解"""
    df = single_input(dfs, 'data_split')
    method = args.method or 'row_split'

    if method == 'column_split':
        if not args.delimiter:
            raise ValueError('column_split 必须提供 --delimiter')
        columns = resolve_columns(df, args.columns)
        result = df.copy()
        for col in columns:
            expanded = result[col].astype(str).str.split(str(args.delimiter), expand=True)
            for pos in range(expanded.shape[1]):
                result['%s_%d' % (col, pos + 1)] = expanded[pos]
            result = result.drop(columns=[col])
        return {'output.csv': result}

    if method == 'column_select':
        columns = resolve_columns(df, args.columns)
        return {'output.csv': df[columns].reset_index(drop=True)}

    if method == 'row_split':
        test_size = 0.2 if args.test_size is None else args.test_size
        train, test = train_test_split(df, test_size=test_size, random_state=args.random_state or 42)
        return {'train.csv': train.reset_index(drop=True), 'test.csv': test.reset_index(drop=True)}

    if method == 'svd':
        from sklearn.decomposition import TruncatedSVD
        columns = resolve_columns(df, args.columns, numeric_only=True)
        if not columns:
            raise ValueError('没有可用于 SVD 分解的数值列')
        n_components = 2 if args.n_components is None else args.n_components
        svd = TruncatedSVD(n_components=n_components, random_state=args.random_state or 42)
        values = svd.fit_transform(df[columns].fillna(0))
        result = pd.DataFrame(values, columns=['SVD%d' % (i + 1) for i in range(values.shape[1])])
        return {'output.csv': result}

    raise ValueError('--method 只支持 column_split/column_select/row_split/svd，当前: %s' % method)


@register('sample')
def sample(args, dfs):
    """采样：random 随机 / stratified 分层 / oversample 过采样 / undersample 欠采样"""
    df = single_input(dfs, 'sample')
    method = args.method or 'random'
    random_state = args.random_state or 42

    if method == 'random':
        if (args.n is None) == (args.frac is None):
            raise ValueError('random 采样必须且只能提供 --n 或 --frac 之一')
        result = df.sample(n=args.n, frac=args.frac, random_state=random_state)
        return {'output.csv': result.reset_index(drop=True)}

    if method in ('stratified', 'oversample', 'undersample'):
        if not args.label:
            raise ValueError('%s 采样必须提供 --label（分层/重采样的类别列）' % method)
        if args.label not in df.columns:
            raise ValueError('类别列不存在: %s' % args.label)
        counts = df[args.label].value_counts()
        if len(counts) < 2:
            raise ValueError('类别列 %s 只有一个取值，无法分层/重采样' % args.label)

        if method == 'stratified':
            if args.n is None and args.frac is None:
                raise ValueError('stratified 采样必须提供 --n 或 --frac')
            train_size = args.n if args.n is not None else int(len(df) * args.frac)
            sampled, _ = train_test_split(
                df, train_size=train_size, stratify=df[args.label], random_state=random_state)
            return {'output.csv': sampled.reset_index(drop=True)}

        parts = []
        if method == 'oversample':
            top = counts.max()
            for value in counts.index:
                part = df[df[args.label] == value]
                if len(part) < top:
                    part = resample(part, replace=True, n_samples=int(top), random_state=random_state)
                parts.append(part)
        else:
            bottom = counts.min()
            for value in counts.index:
                part = df[df[args.label] == value]
                if len(part) > bottom:
                    part = resample(part, replace=False, n_samples=int(bottom), random_state=random_state)
                parts.append(part)
        return {'output.csv': pd.concat(parts, ignore_index=True)}

    raise ValueError('--method 只支持 random/stratified/oversample/undersample，当前: %s' % method)
