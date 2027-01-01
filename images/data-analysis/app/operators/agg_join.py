"""聚合与关联算子：group_aggregate / join_tables / union_tables 走 DuckDB SQL，
pivot_table / melt_table / crosstab_table 走 pandas 成熟实现。
"""
import pandas as pd

from . import _utils

_AGG_SQL = {
    'sum': 'SUM(%s)', 'avg': 'AVG(%s)', 'mean': 'AVG(%s)',
    'min': 'MIN(%s)', 'max': 'MAX(%s)', 'count': 'COUNT(%s)',
    'count_distinct': 'COUNT(DISTINCT %s)', 'std': 'STDDEV_SAMP(%s)',
    'first': 'FIRST(%s)',
}


def _parse_aggregations(spec):
    if isinstance(spec, dict):
        pairs = [(str(col), str(func), '%s_%s' % (col, func)) for col, func in spec.items()]
    elif isinstance(spec, str) and spec.strip().startswith('{'):
        mapping = _utils.parse_json(spec, {}, 'aggregations')
        pairs = [(str(col), str(func), '%s_%s' % (col, func)) for col, func in mapping.items()]
    else:
        pairs = []
        for part in str(spec or '').split(','):
            if not part.strip():
                continue
            pieces = [item.strip() for item in part.split(':')]
            col = pieces[0]
            func = pieces[1] if len(pieces) > 1 and pieces[1] else 'sum'
            alias = pieces[2] if len(pieces) > 2 and pieces[2] else '%s_%s' % (col, func)
            if not col:
                raise ValueError('group_aggregate 聚合项缺少列名: %r' % part)
            pairs.append((col, func, alias))
    if not pairs:
        raise ValueError('group_aggregate 缺少 aggregations 参数')
    for col, func, alias in pairs:
        if func not in _AGG_SQL:
            raise ValueError('group_aggregate 不支持的聚合函数: %r' % func)
    return pairs


def group_aggregate(ctx, upstream, group_cols='', aggregations='', **params):
    df = _utils.first_df(upstream)
    groups = _utils.split_cols(group_cols)
    aggs = _parse_aggregations(aggregations)
    select_parts = [_utils.quote_ident(col) for col in groups]
    for col, func, alias in aggs:
        select_parts.append('%s AS %s' % (_AGG_SQL[func] % _utils.quote_ident(col), _utils.quote_ident(alias)))
    sql = 'SELECT %s FROM df' % ', '.join(select_parts)
    if groups:
        sql += ' GROUP BY ' + ', '.join(_utils.quote_ident(col) for col in groups)
    return _utils.duckdb_query_df(df, sql)


def pivot_table(ctx, upstream, index='', columns='', values='', aggfunc='sum', **params):
    df = _utils.first_df(upstream)
    index_cols = _utils.split_cols(index)
    column_cols = _utils.split_cols(columns)
    if not index_cols or not column_cols:
        raise ValueError('pivot_table 需要 index 与 columns 参数')
    col_arg = column_cols[0] if len(column_cols) == 1 else column_cols
    val_arg = values or None
    piv = pd.pivot_table(df, index=index_cols, columns=col_arg, values=val_arg, aggfunc=aggfunc)
    piv.columns = [
        '_'.join(str(part) for part in col if str(part) != '') if isinstance(col, tuple) else str(col)
        for col in piv.columns
    ]
    return piv.reset_index()


def _two_dfs(upstream, right_node=''):
    if right_node:
        if right_node not in upstream:
            raise ValueError('join_tables 指定的 right_node 不存在: %s' % right_node)
        right = upstream[right_node]
        if not isinstance(right, pd.DataFrame):
            raise TypeError('join_tables 的 right_node 输出不是 DataFrame')
        for name, value in upstream.items():
            if name != right_node and isinstance(value, pd.DataFrame):
                return value, right
        raise ValueError('join_tables 缺少左表 DataFrame')
    dfs = _utils.all_dfs(upstream)
    if len(dfs) < 2:
        raise ValueError('join_tables 需要两个上游 DataFrame')
    return dfs[0], dfs[1]


def join_tables(ctx, upstream, left_col='', right_col='', join_type='inner', right_node='', **params):
    if not left_col or not right_col:
        raise ValueError('join_tables 需要 left_col 与 right_col 参数')
    join_map = {'inner': 'INNER JOIN', 'left': 'LEFT JOIN', 'right': 'RIGHT JOIN',
                'full': 'FULL OUTER JOIN', 'outer': 'FULL OUTER JOIN'}
    if join_type not in join_map:
        raise ValueError('join_tables 不支持的 join_type: %r' % join_type)
    left, right = _two_dfs(upstream, right_node)
    if left_col not in left.columns:
        raise ValueError('join_tables 左表列不存在: %s' % left_col)
    if right_col not in right.columns:
        raise ValueError('join_tables 右表列不存在: %s' % right_col)
    select_parts = ['l.%s' % _utils.quote_ident(col) for col in left.columns]
    left_names = set(left.columns)
    for col in right.columns:
        if col == right_col or col in left_names:
            select_parts.append('r.%s AS %s' % (_utils.quote_ident(col), _utils.quote_ident('%s_right' % col)))
        else:
            select_parts.append('r.%s' % _utils.quote_ident(col))
    sql = 'SELECT %s FROM l %s r ON l.%s = r.%s' % (
        ', '.join(select_parts), join_map[join_type],
        _utils.quote_ident(left_col), _utils.quote_ident(right_col))
    return _utils.duckdb_query_frames({'l': left, 'r': right}, sql)


def union_tables(ctx, upstream, mode='all', **params):
    dfs = _utils.all_dfs(upstream)
    if mode not in ('all', 'distinct'):
        raise ValueError('union_tables 不支持的 mode: %r' % mode)
    if len(dfs) == 1:
        return dfs[0]
    keyword = ' UNION ALL ' if mode == 'all' else ' UNION '
    frames = {}
    selects = []
    for idx, df in enumerate(dfs):
        name = 'df_%d' % idx
        frames[name] = df
        selects.append('SELECT * FROM %s' % name)
    return _utils.duckdb_query_frames(frames, keyword.join(selects))


def melt_table(ctx, upstream, id_vars='', value_vars='', var_name='variable',
               value_name='value', **params):
    df = _utils.first_df(upstream)
    id_cols = _utils.split_cols(id_vars)
    if not id_cols:
        raise ValueError('melt_table 缺少 id_vars 参数')
    val_cols = _utils.split_cols(value_vars) or None
    return pd.melt(df, id_vars=id_cols, value_vars=val_cols,
                   var_name=var_name, value_name=value_name)


def crosstab_table(ctx, upstream, index='', columns='', values='', aggfunc='sum', **params):
    df = _utils.first_df(upstream)
    index_cols = _utils.split_cols(index)
    column_cols = _utils.split_cols(columns)
    if not index_cols or not column_cols:
        raise ValueError('crosstab_table 需要 index 与 columns 参数')
    index_arg = df[index_cols[0]] if len(index_cols) == 1 else [df[col] for col in index_cols]
    column_arg = df[column_cols[0]] if len(column_cols) == 1 else [df[col] for col in column_cols]
    if values:
        table = pd.crosstab(index_arg, column_arg, values=df[values], aggfunc=aggfunc)
    else:
        table = pd.crosstab(index_arg, column_arg)
    table.columns = [
        '_'.join(str(part) for part in col if str(part) != '') if isinstance(col, tuple) else str(col)
        for col in table.columns
    ]
    return table.reset_index()
