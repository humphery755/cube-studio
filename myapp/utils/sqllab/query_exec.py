"""sqllab 查询执行：校验引擎与连接串方言后真实执行，任何失败原样上抛。

历史缺陷：handle_task 只对 mysql/postgres 执行，其他已注册引擎不执行却把任务标 success（假成功）。
本模块是所有引擎的统一执行入口。
"""
import pandas as pd
from sqlalchemy import create_engine

# 引擎标签 → SQLAlchemy 方言名。只注册平台有驱动的引擎；未在此表的引擎一律拒绝执行。
SUPPORTED_ENGINES = {
    'mysql': 'mysql',
    'postgres': 'postgresql',
    'clickhouse': 'clickhouse',
    'hive': 'hive',
    'presto': 'presto',
    'impala': 'impala',
}


def execute_query(engine_arg1, engine_uri, sql):
    """校验引擎标签与连接串方言一致后执行查询，返回 DataFrame

    未知引擎抛 RuntimeError；方言不匹配抛 RuntimeError；连接/语法错误原样上抛。
    """
    expected_dialect = SUPPORTED_ENGINES.get(engine_arg1)
    if not expected_dialect:
        raise RuntimeError('引擎未实现: %s（支持 %s）' % (engine_arg1, ','.join(sorted(SUPPORTED_ENGINES))))
    engine = create_engine(engine_uri)
    if engine.dialect.name != expected_dialect:
        raise RuntimeError('引擎 %s 与连接串方言 %s 不匹配，请检查引擎选择与连接串' % (
            engine_arg1, engine.dialect.name))
    return pd.read_sql_query(sql, engine)
