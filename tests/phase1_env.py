"""Phase 1 集成脚本的共享环境引导。

与 run.sh derive_backend_env 同口径：从 .env.local 的 MYSQL_URL/MYSQL_USER/MYSQL_PASSWD
构造 config.py 需要的 MYSQL_SERVICE。必须在导入 myapp 之前调用。
"""
import os
from urllib.parse import quote


def ensure_mysql_service():
    if os.getenv('MYSQL_SERVICE'):
        return
    for name in ('MYSQL_URL', 'MYSQL_USER', 'MYSQL_PASSWD'):
        if not os.getenv(name):
            raise RuntimeError('缺少环境变量 %s，请先 source .env.local' % name)

    url = os.environ['MYSQL_URL'].split('://', 1)[1]
    if '@' in url:
        url = url.split('@', 1)[1]
    db = ''
    if '/' in url:
        db = url.split('/', 1)[1].split('?', 1)[0]
        url = url.split('/', 1)[0]
    host, port = (url, '3306')
    if ':' in url:
        host, port = url.rsplit(':', 1)
    db = os.getenv('MYSQL_DB') or db or 'kubeflow'
    os.environ['MYSQL_SERVICE'] = 'mysql+pymysql://%s:%s@%s:%s/%s?charset=utf8mb4' % (
        quote(os.environ['MYSQL_USER'], safe=''),
        quote(os.environ['MYSQL_PASSWD'], safe=''),
        host, port, db,
    )
