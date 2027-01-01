"""算子公共工具：DataFrame 输入输出适配与 DuckDB 执行内核封装。

选型：文件读取/关系代数/窗口函数走 DuckDB（MIT，进程内 OLAP 引擎，含 read_csv_auto /
read_json_auto / read_parquet 与完整窗口 SQL）；行/列处理与透视走 pandas（BSD）；
特征/机器学习走 scikit-learn（BSD）。本模块只做适配，不手写算法。
duckdb 延迟导入：本地单测环境未安装时由测例 skipIf 跳过，不静默降级。
"""
import json

import pandas as pd


def first_df(upstream):
    if not upstream:
        raise ValueError('当前算子没有上游节点输出')
    for value in upstream.values():
        if isinstance(value, pd.DataFrame):
            return value
    raise TypeError('上游节点输出中没有 DataFrame')


def all_dfs(upstream):
    dfs = [value for value in upstream.values() if isinstance(value, pd.DataFrame)]
    if not dfs:
        raise ValueError('当前算子没有上游 DataFrame 输出')
    return dfs


def split_cols(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [item.strip() for item in str(value).split(',') if item.strip()]


def parse_bool(value, default=False):
    if value is None or value == '':
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ('1', 'true', 'yes', 'y', '是'):
        return True
    if text in ('0', 'false', 'no', 'n', '否'):
        return False
    raise ValueError('无法解析布尔参数: %r' % (value,))


def parse_int(value, default):
    if value is None or value == '':
        return int(default)
    return int(str(value).strip())


def parse_json(value, default=None, name='参数'):
    if value is None or value == '':
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except ValueError:
        raise ValueError('%s 不是合法 JSON: %r' % (name, value))


def quote_ident(name):
    return '"' + str(name).replace('"', '""') + '"'


def quote_str(value):
    return "'" + str(value).replace("'", "''") + "'"


def duckdb_connect():
    import duckdb
    return duckdb.connect()


def duckdb_query(sql):
    con = duckdb_connect()
    try:
        return con.execute(sql).fetchdf()
    finally:
        con.close()


def duckdb_query_frames(frames, sql):
    con = duckdb_connect()
    try:
        for name, frame in frames.items():
            con.register(name, frame)
        return con.execute(sql).fetchdf()
    finally:
        con.close()


def duckdb_query_df(df, sql):
    return duckdb_query_frames({'df': df}, sql)


def read_file(path, fmt, delimiter=','):
    """按格式读取数据文件（DuckDB 文件函数），统一返回 DataFrame。"""
    if not path:
        raise ValueError('文件路径不能为空')
    fmt = (fmt or '').strip().lower()
    if fmt == 'csv':
        sql = 'SELECT * FROM read_csv_auto(%s, delim=%s)' % (
            quote_str(path), quote_str(delimiter or ','))
        return duckdb_query(sql)
    if fmt in ('json', 'jsonl'):
        return duckdb_query('SELECT * FROM read_json_auto(%s)' % quote_str(path))
    if fmt == 'parquet':
        return duckdb_query('SELECT * FROM read_parquet(%s)' % quote_str(path))
    raise ValueError('不支持的文件格式: %r' % fmt)
