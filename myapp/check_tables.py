#!/usr/bin/env python
"""按 SQLALCHEMY_DATABASE_URI 的方言检查元数据表完整性（G5-2，环境受限档）。

mysql：查 information_schema.tables 的 table_schema=<库名>；
postgresql（含 kingbase 协议族）：查 information_schema.tables 的 table_schema='public'；
dm（达梦）：查 ALL_TABLES 的 OWNER=<库名大写>（DM 元数据库为 schema，标识符默认大写）。
oceanbase 走 mysql 协议族。未知方言显式报错列出支持方言；缺表时报错并给出针对性的重建提示，禁止静默降级。
本模块为自包含脚本（不 import myapp 包，跑在应用 boot 之前），底部无条件调用
check_tables() 保持历史契约；方言判定逻辑与 create_db.py 各自独立，改动需对齐。
"""
import os
import sys

from sqlalchemy.engine import url as sa_url

# 平台元数据库支持的方言；未知方言在 check_plan 里显式报错
SUPPORTED_META_DIALECTS = ('mysql', 'postgresql', 'dm')

# 平台元数据表白名单（SQLAlchemy + FAB + 平台自建表）
EXPECTED_TABLES = [
    'ab_permission', 'ab_permission_view', 'ab_permission_view_role', 'ab_register_user',
    'ab_role', 'ab_user', 'ab_user_role', 'ab_view_menu', 'alembic_version', 'dimension',
    'docker', 'images', 'inferenceservice', 'job_template', 'logs', 'metadata_metric', 'model',
    'nni', 'notebook', 'pipeline', 'project', 'project_user', 'repository', 'run',
    'service', 'task', 'metadata_table', 'workflow',
]


def parse_uri(uri_str):
    """校验 URI 非空并返回 make_url 结果。"""
    if not uri_str:
        raise ValueError('缺少 SQLALCHEMY_DATABASE_URI（或 MYSQL_SERVICE），无法检查元数据表')
    return sa_url.make_url(uri_str)


def dialect_from_uri(uri_str):
    """按连接串 drive name 判定元数据库方言；未知方言显式报错列出支持的方言。"""
    uri = parse_uri(uri_str)
    driver = uri.drivername.lower()
    if driver.startswith('mysql') or driver.startswith('mariadb') or driver.startswith('oceanbase'):
        return 'mysql'
    if driver.startswith('postgresql') or driver.startswith('kingbase'):
        return 'postgresql'
    if driver.startswith('dm') or driver.startswith('dameng'):
        return 'dm'
    raise ValueError('不支持的元数据库方言: %s（支持 %s）' % (driver, ', '.join(SUPPORTED_META_DIALECTS)))


def check_plan(uri_str):
    """按方言返回表检查计划：{dialect, schema, query}。schema 为过滤的库/schema 名。"""
    uri = parse_uri(uri_str)
    dialect = dialect_from_uri(uri_str)
    if dialect == 'mysql':
        return {
            'dialect': 'mysql',
            'schema': uri.database,
            'query': 'SELECT table_name FROM information_schema.tables WHERE table_schema = %s',
        }
    if dialect == 'dm':
        return {
            'dialect': 'dm',
            'schema': (uri.database or '').upper(),
            'query': 'SELECT TABLE_NAME FROM ALL_TABLES WHERE OWNER = %s',
        }
    # postgresql：PG 元数据表默认落在 public schema
    return {
        'dialect': 'postgresql',
        'schema': 'public',
        'query': 'SELECT table_name FROM information_schema.tables WHERE table_schema = %s',
    }


def check_tables():
    uri_str = os.getenv('SQLALCHEMY_DATABASE_URI') or os.getenv('MYSQL_SERVICE', '')
    if not uri_str:
        return
    plan = check_plan(uri_str)
    uri = parse_uri(uri_str)

    if plan['dialect'] == 'mysql':
        import pymysql
        conn = pymysql.connect(host=uri.host, port=uri.port, user=uri.username,
                               password=uri.password, charset='utf8')
        cursor = conn.cursor()
        cursor.execute(plan['query'], (plan['schema'],))
        results = [item[0] for item in cursor.fetchall()]
        cursor.close()
        conn.close()
    elif plan['dialect'] == 'dm':
        import sqlalchemy as sa
        engine = sa.create_engine(uri_str)
        with engine.connect() as conn:
            results = [row[0] for row in conn.execute(sa.text(plan['query']), (plan['schema'],)).fetchall()].copy()[:]
        engine.dispose()
    else:
        import psycopg2
        conn = psycopg2.connect(host=uri.host, port=uri.port or 5432, user=uri.username,
                                password=uri.password, dbname=plan['schema'])
        cursor = conn.cursor()
        cursor.execute(plan['query'], (plan['schema'],))
        results = [item[0] for item in cursor.fetchall()]
        cursor.close()
        conn.close()
    print(results)

    missing = [t for t in EXPECTED_TABLES if t not in results]
    if missing:
        drop_hint = ('mysql: drop database %s' % plan['schema']
                     if plan['dialect'] == 'mysql'
                     else ('dm: drop schema %s cascade 后重建' % plan['schema']
                           if plan['dialect'] == 'dm'
                           else 'postgresql: drop schema %s cascade 后重建' % plan['schema']))
        print('%s db下，table %s不完整，请\n1、%s\n2、重启当前pod'
              % (plan['schema'], ','.join(missing), drop_hint))
        sys.exit(1)


check_tables()