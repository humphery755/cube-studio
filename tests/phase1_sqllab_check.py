"""Phase 1 sqllab 集成验证脚本。

在应用上下文内直接调用 handle_task（celery 任务体本身，dev 无 worker/Redis 不可用时的真实调用链），
验证：真实执行返回结果；坏连接串 → status=failure + err_msg（假成功缺陷消除的直接证据）。
运行方式：bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/phase1_sqllab_check.py'
"""
import datetime
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, db
from myapp.models.model_sqllab_query import Sqllab_Query
from myapp.utils.sqllab.base_impl import Base_Impl, handle_task

RESULT_DIR = '/data/k8s/kubeflow/global/sqllab/result'

results = []


def check(name, fn):
    try:
        fn()
        results.append((name, 'PASS', ''))
    except AssertionError as e:
        results.append((name, 'FAIL', str(e)))
    except Exception:
        results.append((name, 'ERROR', traceback.format_exc()))


def create_query(engine, uri, sql):
    q = Sqllab_Query(
        submit_time=datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        engine_arg1=engine,
        engine_arg2=uri,
        qsql=sql,
        username='admin',
    )
    db.session.add(q)
    db.session.commit()
    return q.id


def refresh_query(qid):
    # handle_task 用独立 session 提交；db.session 可能持有 REPEATABLE READ 快照事务，
    # 先 rollback 结束它再读，否则读到的是提交前的快照
    db.session.rollback()
    db.session.expire_all()
    return db.session.query(Sqllab_Query).filter_by(id=qid).first()


def scenario_execute_success():
    qid = create_query('mysql', os.environ['MYSQL_SERVICE'], 'select 1 as a limit 1')
    stage, status, err_msg = handle_task(qid, username='admin')
    q = refresh_query(qid)
    csv_path = os.path.join(RESULT_DIR, '%s.csv' % qid)
    try:
        assert status == 'success' and q.status == 'success', (q.status, (err_msg or '')[:200])
        assert os.path.exists(csv_path), csv_path
        res = Base_Impl().get_result(qid)
        assert res['err_msg'] == '', res['err_msg'][:200]
        assert res['result'][0][0] == 'a' and int(res['result'][1][0]) == 1, res['result'][:2]
    finally:
        _cleanup(qid)


def scenario_failure_not_fake_success():
    qid = create_query('mysql', 'mysql+pymysql://u:p@127.0.0.1:1/db', 'select 1 as a limit 1')
    stage, status, err_msg = handle_task(qid, username='admin')
    q = refresh_query(qid)
    try:
        # 假成功缺陷的直接证据：执行失败必须落 failure 且带 err_msg
        assert status == 'failure' and q.status == 'failure', (q.status, status)
        assert q.err_msg and 'OperationalError' in q.err_msg, (q.err_msg or '')[:200]
        assert not os.path.exists(os.path.join(RESULT_DIR, '%s.csv' % qid))
    finally:
        _cleanup(qid)


def scenario_unknown_engine_fails():
    qid = create_query('oracle', 'oracle://h:1521/db', 'select 1 as a limit 1')
    stage, status, err_msg = handle_task(qid, username='admin')
    q = refresh_query(qid)
    try:
        assert q.status == 'failure' and '引擎未实现' in (q.err_msg or ''), (q.err_msg or '')[:200]
    finally:
        _cleanup(qid)


def scenario_uppercase_limit_ok():
    # issue #1：SQL 关键字大小写不敏感，大写 LIMIT 不应被误拒（原先子串匹配只认小写 limit）
    qid = create_query('mysql', os.environ['MYSQL_SERVICE'], 'select 1 as a LIMIT 1')
    stage, status, err_msg = handle_task(qid, username='admin')
    q = refresh_query(qid)
    try:
        assert status == 'success' and q.status == 'success', (q.status, (err_msg or '')[:200])
    finally:
        _cleanup(qid)


def scenario_no_limit_rejected():
    # 确无 limit 关键字的查询仍应被拒（保证放宽后没放过关）
    qid = create_query('mysql', os.environ['MYSQL_SERVICE'], 'select 1 as a')
    stage, status, err_msg = handle_task(qid, username='admin')
    q = refresh_query(qid)
    try:
        assert q.status == 'failure' and 'limit' in (q.err_msg or ''), (q.err_msg or '')[:200]
    finally:
        _cleanup(qid)


def _cleanup(qid):
    q = db.session.query(Sqllab_Query).filter_by(id=qid).first()
    if q:
        db.session.delete(q)
        db.session.commit()
    csv_path = os.path.join(RESULT_DIR, '%s.csv' % qid)
    if os.path.exists(csv_path):
        os.remove(csv_path)


def main():
    with app.app_context():
        check('真实执行：mysql select 1 limit 1 → success + 结果 CSV', scenario_execute_success)
        check('坏连接串 → failure + err_msg（假成功消除）', scenario_failure_not_fake_success)
        check('未注册引擎（impala）→ failure + 引擎未实现', scenario_unknown_engine_fails)
        check('大写 LIMIT 关键字放行（issue #1）', scenario_uppercase_limit_ok)
        check('确无 limit 仍被拒', scenario_no_limit_rejected)
    failed = [r for r in results if r[1] != 'PASS']
    for name, status, detail in results:
        print('%s  %s' % (status, name))
        if detail:
            print('      %s' % detail[:600])
    print('\n结果: %d 通过 / %d 失败' % (len(results) - len(failed), len(failed)))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
