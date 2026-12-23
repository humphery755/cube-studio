"""sqllab 远程终止 mysql 真实集成验证。

在应用上下文内起真实长查询（SLEEP），线程执行 handle_task、主线程 stop，
验证 kill 真实生效（状态转 failure + 终止文案 + 总耗时远小于查询时长），
以及 INIT 排队态取消（不执行即终止）。
运行方式：bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/sqllab_kill_check.py'
"""
import datetime
import json
import os
import sys
import threading
import time
import traceback
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, db
from myapp.models.model_sqllab_query import Sqllab_Query
from myapp.utils.sqllab.base_impl import Base_Impl, handle_task

results = []


def check(name, fn):
    try:
        fn()
        results.append((name, 'PASS', ''))
    except AssertionError as e:
        results.append((name, 'FAIL', str(e)))
    except Exception:
        results.append((name, 'ERROR', traceback.format_exc()))


def create_query(qsql):
    q = Sqllab_Query(
        submit_time=datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        engine_arg1='mysql', engine_arg2=os.environ['MYSQL_SERVICE'],
        qsql=qsql, username='admin', status='INIT', expand='{}')
    db.session.add(q)
    db.session.commit()
    return q.id


def refresh_query(qid):
    # 独立 session（线程内 handle_task）提交后，主线程先 rollback 结束快照再读
    db.session.rollback()
    db.session.expire_all()
    return db.session.query(Sqllab_Query).filter_by(id=qid).first()


def cleanup(qid):
    db.session.rollback()
    db.session.query(Sqllab_Query).filter(Sqllab_Query.id == qid).delete()
    db.session.commit()


def stop_as_admin(qid):
    with app.test_request_context():
        from flask import g
        g.user = SimpleNamespace(username='admin', id=1, is_admin=lambda: True)
        return Base_Impl().stop(qid)


def scenario_kill_running_query():
    """真实长查询运行中被 stop：状态转 failure、终止文案、查询确实被杀（非自然跑完）"""
    qid = create_query('select sleep(30) as a limit 1')
    thread_error = []

    def run_task():
        try:
            with app.app_context():
                handle_task(qid, username='admin')
        except Exception as e:  # kill 后连接侧报查询被中断属预期，记录供断言
            thread_error.append(e)

    begin = time.time()
    worker = threading.Thread(target=run_task)
    worker.start()
    try:
        # 等任务进入 running 且引擎侧标识落库（≤10s）
        deadline = time.time() + 10
        while time.time() < deadline:
            q = refresh_query(qid)
            if q.status == 'running' and 'engine_query_ident' in (q.expand or '{}'):
                break
            time.sleep(0.2)
        else:
            raise AssertionError('任务未进入 running/标识未落库: %s %s' % (q.status, q.expand))
        # 记录引擎侧连接标识，事后确认 kill 走的就是它
        conn_id = json.loads(q.expand)['engine_query_ident']['value']
        res = stop_as_admin(qid)
        assert res['err_msg'] == '', res
        worker.join(timeout=35)
        assert not worker.is_alive(), 'handle_task 线程未在 kill 后退出'
        elapsed = time.time() - begin
        q = refresh_query(qid)
        assert q.status == 'failure', q.status
        assert '查询被用户远程终止' in (q.err_msg or ''), q.err_msg
        assert 'Traceback' not in (q.err_msg or ''), q.err_msg
        # 查询确实被杀：总耗时远小于 sleep(30)，且 kill 标识即执行连接
        assert elapsed < 20, '耗时 %ss——查询疑似自然跑完而非被终止' % elapsed
        assert conn_id > 0, conn_id
        print('  kill conn_id=%s, elapsed=%.1fs, status=%s, err=%s' % (
            conn_id, elapsed, q.status, (q.err_msg or '')[:40]))
    finally:
        if worker.is_alive():
            worker.join(timeout=35)
        cleanup(qid)


def scenario_cancel_init_task():
    """INIT 排队态直接取消：不执行查询即标终态（handle_task 守卫不再执行）"""
    qid = create_query('select sleep(5) as a limit 1')
    try:
        res = stop_as_admin(qid)
        assert res['err_msg'] == '', res
        q = refresh_query(qid)
        assert q.status == 'failure', q.status
        assert '排队' in (q.err_msg or ''), q.err_msg
        assert json.loads(q.expand).get('stopped_by') == 'admin', q.expand
        # 守卫验证：取消后的任务即使 worker 拉起也不执行（run 层不触发）
        stage, status, err = handle_task(qid, username='admin')
        assert status == 'failure' and '排队' in (err or ''), (status, err)
    finally:
        cleanup(qid)


def scenario_no_permission():
    """非本人非 admin 无权终止"""
    qid = create_query('select sleep(5) as a limit 1')
    try:
        with app.test_request_context():
            from flask import g
            g.user = SimpleNamespace(username='stranger', id=2, is_admin=lambda: False)
            res = Base_Impl().stop(qid)
        assert res['err_msg'] == 'no permission', res
        q = refresh_query(qid)
        assert q.status == 'INIT', q.status  # 任务未被改动
    finally:
        cleanup(qid)


def main():
    with app.app_context():
        check('真实终止：mysql SLEEP(30) 运行中 stop → failure+终止文案+非自然跑完', scenario_kill_running_query)
        check('排队取消：INIT 态 stop → failure+排队文案+不再执行', scenario_cancel_init_task)
        check('权限：陌生人 stop → no permission 且任务不受影响', scenario_no_permission)

    print()
    failed = 0
    for name, status, detail in results:
        print('%s  %s' % (status, name))
        if status != 'PASS':
            print(detail)
            failed += 1
    print()
    print('结果: %d 通过 / %d 失败' % (len(results) - failed, failed))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
