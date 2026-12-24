"""D1 sqllab 保存为数据集集成验收：真实查询→保存→explore 真读→清理。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/sqllab_dataset_check.py'
"""
import os
import sys
import traceback
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, db
from myapp.models.model_sqllab_query import Sqllab_Query
from myapp.models.model_dataset import Dataset
from myapp.utils.sqllab.base_impl import handle_task
from myapp.views.view_sqllab import Sqllab_Query_View
from myapp.views.view_dataset import Dataset_ModelView_Api

results = []


def check(name, fn):
    try:
        fn()
        results.append((name, 'PASS', ''))
    except AssertionError as e:
        results.append((name, 'FAIL', str(e)))
    except Exception:
        results.append((name, 'ERROR', traceback.format_exc()))


def _user():
    return SimpleNamespace(username='admin', id=1, is_admin=lambda: True)


def scenario_query_save_explore():
    qid = None
    dataset_id = None
    try:
        import datetime
        q = Sqllab_Query(
            submit_time=datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            engine_arg1='mysql', engine_arg2=os.environ['MYSQL_SERVICE'],
            qsql="select 1 as a, 'x' as b union all select 2, 'y' union all select 3, 'z' union all select 4, 'p' union all select 5, 'q' limit 5", username='admin', status='INIT', expand='{}')
        db.session.add(q)
        db.session.commit()
        qid = q.id
        # 真实执行（handle_task 同步链）
        with app.test_request_context():
            from flask import g
            g.user = _user()
            stage, status, err = handle_task(qid, username='admin')
        assert status == 'success', (status, (err or '')[:200])
        # 保存为数据集
        with app.test_request_context(method='POST', json={}):
            from flask import g
            g.user = _user()
            res = Sqllab_Query_View().save_dataset(qid)
        assert res['err_msg'] == '', res
        dataset_id = res['dataset_id']
        row = db.session.query(Dataset).filter_by(id=dataset_id).first()
        db.session.rollback()
        assert row.path == '/data/k8s/kubeflow/global/sqllab/result/%s.csv' % qid, row.path
        # explore 真实读（Phase 1 端点链路：经 view explore 方法）
        with app.test_request_context():
            from flask import g
            g.user = _user()
            resp = Dataset_ModelView_Api().explore(dataset_id)
        body = resp.get_json() if hasattr(resp, 'get_json') else resp
        assert body.get('status', 0) == 0, body
        report = body['result']
        assert report['shape']['rows'] == 5 and report['shape']['columns'] == 2, report['shape']
        assert report['columns'][0]['name'] == 'a', report['columns'][0]
        head = report['head']
        # preview_rows 形态：[{row_idx, row: {列名: 值}, truncated_cells}]
        first = head[0]
        cell = first['row']['a']
        assert str(cell) == '1', first
        print('  dataset=%s path=%s shape=%s explore 首行 a=1 ✓' % (dataset_id, row.path, report['shape']))
    finally:
        db.session.rollback()
        if dataset_id:
            db.session.query(Dataset).filter(Dataset.id == dataset_id).delete()
        if qid:
            db.session.query(Sqllab_Query).filter(Sqllab_Query.id == qid).delete()
            path = '/data/k8s/kubeflow/global/sqllab/result/%s.csv' % qid
            if os.path.exists(path):
                os.remove(path)
        db.session.commit()


def main():
    check('查询→保存→explore 真读→清理', scenario_query_save_explore)
    print()
    failed = sum(1 for _, s, _ in results if s != 'PASS')
    for name, status, detail in results:
        print('%s  %s' % (status, name))
        if detail and status != 'PASS':
            print(detail)
    print()
    print('结果: %d 通过 / %d 失败' % (len(results) - failed, failed))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
