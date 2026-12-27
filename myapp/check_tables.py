#!/usr/bin/env python
"""按 SQLALCHEMY_DATABASE_URI 的方言检查元数据表完整性（G5-2，环境受限档）。

mysql：查 information_schema.tables 的 table_schema=<库名>；
postgresql：查 information_schema.tables 的 table_schema='public'（PG 默认 schema）。
未知方言显式报错列出支持方言；缺表时报错并给出针对性的重建提示，禁止静默降级。
"""
import os
import sys

from sqlalchemy.engine import url as sa_url

from myapp.create_db import dialect_from_uri, SUPPORTED_META_DIALECTS

# 平台元数据表白名单（SQLAlchemy + FAB + 平台自建表）
EXPECTED_TABLES = [
    'ab_permission', 'ab_permission_view', 'ab_permission_view_role', 'ab_register_user',
    'ab_role', 'ab_user', 'ab_user_role', 'ab_view_menu', 'alembic_version', 'dimension',
    'docker', 'images', 'inferenceservice', 'job_template', 'logs', 'metadata_metric', 'model',
    'nni', 'notebook', 'pipeline', 'project', 'project_user', 'repository', 'run',
    'service', 'task', 'metadata_table', 'workflow',
]


def check_plan(uri_str):
    """按方言返回表检查计划：{dialect, schema, query}。schema 为过滤的库/schema 名。"""
    uri = sa_url.make_url(uri_str)
    dialect = dialect_from_uri(uri_str)
    if dialect == 'mysql':
        return {
            'dialect': 'mysql',
            'schema': uri.database,
            'query': 'SELECT table_name FROM information_schema.tables WHERE table_schema = %s',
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
    uri = sa_url.make_url(uri_str)

    if plan['dialect'] == 'mysql':
        import pymysql
        conn = pymysql.connect(host=uri.host, port=uri.port, user=uri.username,
                               password=uri.password, charset='utf8')
    else:
        import psycopg2
        conn = psycopg2.connect(host=uri.host, port=uri.port or 5432, user=uri.username,
                                password=uri.password, dbname=plan['schema'])

    try:
        with conn.cursor() as cursor:
            cursor.execute(plan['query'], (plan['schema'],))
            results = [item[0] for item in cursor.fetchall()]
        print(results)
        missing = [t for t in EXPECTED_TABLES if t not in results]
        if missing:
            drop_hint = ('mysql: drop database %s' % plan['schema']
                         if plan['dialect'] == 'mysql'
                         else 'postgresql: drop schema %s cascade 后重建' % plan['schema'])
            print('%s db下，table %s不完整，请\n1、%s\n2、重启当前pod'
                  % (plan['schema'], ','.join(missing), drop_hint))
            sys.exit(1)
    finally:
        conn.close()


if __name__ == '__main__':
    check_tables()