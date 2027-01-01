#!/usr/bin/env python
"""按 SQLALCHEMY_DATABASE_URI 的方言初始化平台元数据库（G5-2，环境受限档）。

mysql/pymysql：反引号库名 + CREATE DATABASE IF NOT EXISTS 幂等建库（已存在不报错）；
postgresql/psycopg2：双引号库名，PG 无 IF NOT EXISTS，先查 pg_database 再建；
oceanbase 走 mysql 协议族、kingbase 走 postgresql 协议族（国产库 L40-1 改判）；
dm（达梦，dm+dmPython 方言）：元数据库在 DM 中是 schema，查 SYSOBJECTS 后 CREATE SCHEMA。
未知方言显式报错并列明支持的方言，禁止静默跳过。

注意：本模块为自包含脚本（不 import myapp 包），entrypoint.sh/run.sh 以脚本方式执行，
跑在应用 boot 之前；底部无条件调用 init_db() 保持历史契约（既有测试在导入时驱动初始化）。
方言判定逻辑与 check_tables.py 各自独立（同为自包含脚本），改动需对齐。
真实 PG/DM 验证依赖实例（当前 .env.local 为 MariaDB），PG/DM 分支为配置面评价。
"""
import os

from sqlalchemy.engine import url as sa_url

# 平台元数据库支持的方言；未知方言在 init_plan 里显式报错
SUPPORTED_META_DIALECTS = ('mysql', 'postgresql', 'dm')


def parse_uri(uri_str):
    """校验 URI 非空并返回 make_url 结果。"""
    if not uri_str:
        raise ValueError('缺少 SQLALCHEMY_DATABASE_URI（或 MYSQL_SERVICE），无法初始化元数据库')
    return sa_url.make_url(uri_str)


def dialect_from_uri(uri_str):
    """按连接串 drive name 判定元数据库方言；未知方言显式报错列出支持的方言。

    国产库按协议族归类：oceanbase→mysql 族，kingbase→postgresql 族，dm/达梦→dm 族。
    """
    uri = parse_uri(uri_str)
    driver = uri.drivername.lower()
    if driver.startswith('mysql') or driver.startswith('mariadb') or driver.startswith('oceanbase'):
        return 'mysql'
    if driver.startswith('postgresql') or driver.startswith('kingbase'):
        return 'postgresql'
    if driver.startswith('dm') or driver.startswith('dameng'):
        return 'dm'
    raise ValueError('不支持的元数据库方言: %s（支持 %s）' % (driver, ', '.join(SUPPORTED_META_DIALECTS)))


def _quote_ident(dialect, name):
    """按方言给标识符（库名）加引号：mysql 反引号、postgresql 双引号，引号内双写转义。"""
    if dialect == 'mysql':
        return '`%s`' % name.replace('`', '``')
    return '"%s"' % name.replace('"', '""')


def init_plan(uri_str):
    """按方言返回元数据库初始化计划（幂等）。

    mysql: CREATE DATABASE IF NOT EXISTS（已存在直接成功）；
    postgres: PG 无 IF NOT EXISTS，先查 pg_database 再 CREATE DATABASE。
    返回 dict，带 dialect 与具体 SQL 语句；未含库名抛 ValueError。
    """
    uri = parse_uri(uri_str)
    if not uri.database:
        raise ValueError('SQLALCHEMY_DATABASE_URI 里没有库名: %s' % uri_str)
    dialect = dialect_from_uri(uri_str)
    database = uri.database
    if dialect == 'mysql':
        return {
            'dialect': 'mysql',
            'database': database,
            'sql': "CREATE DATABASE IF NOT EXISTS %s DEFAULT   CHARACTER SET utf8 DEFAULT COLLATE utf8_general_ci;" % _quote_ident('mysql', database),
        }
    # postgresql
    if dialect == 'postgresql':
        return {
            'dialect': 'postgresql',
            'database': database,
            'exists_sql': 'SELECT 1 FROM pg_database WHERE datname = %s',
            'create_sql': 'CREATE DATABASE %s' % _quote_ident('postgresql', database),
        }
    # dm（达梦）：元数据库为 schema，标识符默认大写
    return {
        'dialect': 'dm',
        'database': database,
        'schema': database.upper(),
        'exists_sql': 'SELECT 1 FROM SYSOBJECTS WHERE NAME = %s AND TYPE$ = %s',
        'create_sql': 'CREATE SCHEMA %s' % _quote_ident('dm', database.upper()),
    }


def init_db():
    uri_str = os.getenv('SQLALCHEMY_DATABASE_URI') or os.getenv('MYSQL_SERVICE', '')
    if not uri_str:
        return
    plan = init_plan(uri_str)
    uri = parse_uri(uri_str)

    if plan['dialect'] == 'mysql':
        import pymysql
        conn = pymysql.connect(host=uri.host, port=uri.port, user=uri.username,
                               password=uri.password, charset='utf8mb4')
        sql = plan['sql']
        print(sql)
        cursor = conn.cursor()
        cursor.execute(sql)
        conn.commit()
        cursor.close()
        conn.close()
        return

    # postgresql：CREATE DATABASE 不能在事务块内执行，连库用默认 postgres 库
    if plan['dialect'] == 'postgresql':
        import psycopg2
        conn = psycopg2.connect(host=uri.host, port=uri.port or 5432, user=uri.username,
                                password=uri.password, dbname='postgres')
        conn.autocommit = True
        cursor = conn.cursor()
        cursor.execute(plan['exists_sql'], (plan['database'],))
        if cursor.fetchone() is None:
            print(plan['create_sql'])
            cursor.execute(plan['create_sql'])
        conn.commit()
        cursor.close()
        conn.close()
        return

    # dm（达梦）：经 SQLAlchemy 方言（dm+dmPython）执行 schema 存在性检查与建 schema
    import sqlalchemy as sa
    engine = sa.create_engine(uri_str)
    with engine.connect() as conn:
        exists = conn.execute(sa.text(plan['exists_sql']), (plan['schema'], 'SCH')).fetchone()
        if exists is None:
            print(plan['create_sql'])
            conn.execute(sa.text(plan['create_sql']))
            conn.commit()


init_db()