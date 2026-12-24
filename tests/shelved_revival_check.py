"""雪藏功能复活第一批集成验证脚本。

在应用上下文内直接调用视图方法（同一函数体即真实调用链，phase1 同范式），覆盖：
service_pipeline 菜单启用、config GET/POST 契约（权限/坏 body）、web 入口 302 visionPlus、
模板参数化路由注册。GPU 收敛 / priority PUT / 全部应用卡片见 Task 8 追加 section。
运行方式：bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/shelved_revival_check.py'
"""
import json
import os
import sys
import time
import traceback
import unittest as _unittest_mod

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

unittest_Skip = _unittest_mod.SkipTest

from phase1_env import ensure_mysql_service

ensure_mysql_service()

from flask import g
from myapp import app, db
from myapp.models.model_service_pipeline import Service_Pipeline
from myapp.models.model_team import Project
from myapp.security import MyUser
from myapp.views.home import Myapp
from myapp.views.view_service_pipeline import Service_Pipeline_ModelView_Api

results = []


def check(name, fn):
    try:
        fn()
        results.append((name, 'PASS', ''))
    except _unittest_mod.SkipTest as e:
        results.append((name, 'SKIPPED-需双账号', str(e)))
    except AssertionError as e:
        results.append((name, 'FAIL', str(e)))
    except Exception:
        results.append((name, 'ERROR', traceback.format_exc()))


def as_json(response):
    return response.get_json() if hasattr(response, 'get_json') else response


def appbuilder_baseviews():
    from myapp import appbuilder
    return appbuilder.baseviews


def get_view():
    return next(v for v in appbuilder_baseviews() if isinstance(v, Service_Pipeline_ModelView_Api))


def get_admin():
    return db.session.query(MyUser).filter_by(username='admin').first()


def get_other_user():
    return db.session.query(MyUser).filter(MyUser.username != 'admin').first() or None


def make_sp_row():
    project = db.session.query(Project).first()
    assert project is not None, 'dev 库无 Project 行（先 myapp init）'
    sp = Service_Pipeline(
        name='shelved-check-%d' % int(time.time()),
        describe='集成验证用服务流',
        project_id=project.id,
        images='ccr.ccs.tencentyun.com/cube-studio/service-pipeline',
        dag_json='{}',
        config='{}',
        created_by_fk=get_admin().id,  # 真实 REST 创建链会写 created_by，直建行对齐
    )
    db.session.add(sp)
    db.session.commit()
    return sp


def menu_entries():
    view = next(v for v in appbuilder_baseviews() if isinstance(v, Myapp))
    with app.test_request_context('/myapp/menu'):
        data = as_json(view.menu())
    entries = []
    for grp in data:
        entries.append(grp)
        entries.extend(grp.get('children', []))
        for sub in grp.get('children', []):
            entries.extend(sub.get('children', []))
    return entries


# ---------- section A 菜单启用 ----------
sp_row = None
sp_id = None


def scenario_menu_enabled():
    entry = next((e for e in menu_entries() if e.get('name') == 'model_observability'), None)
    assert entry is not None, '菜单缺 model_observability（注释块未解注释）'
    assert not entry.get('disable', False), 'model_observability 仍为 disable'
    assert entry.get('menu_type') == 'api', entry
    assert entry.get('url') == '/service_pipeline_modelview/api/', entry


# ---------- section B 建流（fixture：直接建行，REST 创建链路非本任务被测体） ----------
def scenario_create_sp():
    global sp_row, sp_id
    sp_row = make_sp_row()
    sp_id = sp_row.id  # 落库即缓存 int（后续 request context teardown 会 detach sp_row）
    assert sp_id is not None


# ---------- section C config GET 契约 ----------
def scenario_config_get():
    view = get_view()
    with app.test_request_context('/service_pipeline_modelview/api/config/%s' % sp_id):
        g.user = get_admin()
        data = as_json(view.pipeline_config(str(sp_id)))
    assert data['status'] == 0, data
    for field in ('dag_json', 'config', 'pipeline_ui_config', 'pipeline_jump_button'):
        assert field in data, field
    buttons = {b['name']: b['action_url'] for b in data['pipeline_jump_button']}
    assert '监控' in buttons and buttons['监控'] == '/service_pipeline_modelview/api/web/monitoring/%s' % sp_id, buttons
    assert 'pod' in buttons and buttons['pod'] == '/service_pipeline_modelview/api/web/pod/%s' % sp_id, buttons
    assert data['pipeline_run_button'] == [], '运行按钮应为空（L2 未实现不在编辑器放大）'


# ---------- section D config POST 合法 ----------
def scenario_config_post_ok():
    view = get_view()
    body = {'config': {'a': 1}, 'dag_json': {
        'n1': {'template-group': 'endpoint', 'template': 'mq', 'label': 'x',
               'location': [100, 100], 'task-config': {}}}}
    with app.test_request_context('/service_pipeline_modelview/api/config/%s' % sp_id,
                                  method='POST', data=json.dumps(body),
                                  content_type='application/json'):
        g.user = get_admin()
        data = as_json(view.pipeline_config(str(sp_id)))
    assert data['status'] == 0, data
    db.session.expire_all()
    sp = db.session.query(Service_Pipeline).filter_by(id=sp_id).first()
    dag = json.loads(sp.dag_json)
    assert 'n1' in dag and dag['n1']['template'] == 'mq', dag


# ---------- section E 坏 body 拒绝 ----------
def scenario_config_post_bad_body():
    view = get_view()
    body = {'config': '不是dict', 'dag_json': 123}
    with app.test_request_context('/service_pipeline_modelview/api/config/%s' % sp_id,
                                  method='POST', data=json.dumps(body),
                                  content_type='application/json'):
        g.user = get_admin()
        data = as_json(view.pipeline_config(str(sp_id)))
    assert data is not None and data.get('status') == -1, ('坏 body 未被拒绝: %s' % data)


# ---------- section F 越权拒绝 ----------
def scenario_config_post_forbidden():
    other = get_other_user()
    if other is None:
        raise unittest_Skip('dev 库无第二个用户')
    view = get_view()
    body = {'config': {}, 'dag_json': {}}
    with app.test_request_context('/service_pipeline_modelview/api/config/%s' % sp_id,
                                  method='POST', data=json.dumps(body),
                                  content_type='application/json'):
        g.user = other
        data = as_json(view.pipeline_config(str(sp_id)))
    assert data is not None and data.get('status') == -1, ('越权未被拒绝: %s' % data)


# ---------- section G web 入口 302 visionPlus ----------
def scenario_web_redirect():
    view = get_view()
    with app.test_request_context('/service_pipeline_modelview/api/web/%s' % sp_id):
        g.user = get_admin()
        resp = view.web(str(sp_id))
    location = resp.headers.get('Location', '')
    assert resp.status_code in (301, 302), resp.status_code
    assert location.startswith('/frontend/showOutLink?url='), location
    assert 'scenes%3Dservice_pipeline' in location or 'scenes=service_pipeline' in location, location
    assert ('pipeline_id%3D' + str(sp_id)) in location or ('pipeline_id=' + str(sp_id)) in location, location


# ---------- section H 模板参数化路由注册 ----------
def scenario_template_route_registered():
    rules = [str(r) for r in app.url_map.iter_rules()]
    assert '/service_pipeline_modelview/api/template/list/' in rules, rules
    assert any('/template/list/<service_pipeline_id>' in r for r in rules), rules


# ---------- section I0 任务流 fixture（task 必挂 pipeline；dev 存量行全是 demo 不允许改） ----------
_fixture_pipeline_id = None


def scenario_create_pipeline_fixture():
    global _fixture_pipeline_id
    from myapp.models.model_job import Pipeline
    project = db.session.query(Project).first()
    pipeline = Pipeline(
        name='shelved-check-pl-%d' % int(time.time()),
        describe='集成验证用任务流',
        project_id=project.id,
        dag_json='{}',
        parameter='{}',
        priority='high',
    )
    db.session.add(pipeline)
    db.session.commit()
    _fixture_pipeline_id = pipeline.id


def _cleanup_pipeline_fixture():
    if _fixture_pipeline_id is not None:
        from myapp.models.model_job import Pipeline
        pipeline = db.session.query(Pipeline).filter_by(id=_fixture_pipeline_id).first()
        if pipeline:
            db.session.delete(pipeline)
            db.session.commit()


# ---------- section I GPU 收敛（非 admin 建任务） ----------
_created_user = None
_created_task_ids = []


def _ensure_non_admin_user():
    """F 场景缺的第二个账号：测试自建并自清（Gamma 普通用户）。"""
    global _created_user
    from myapp import security_manager
    existing = db.session.query(MyUser).filter_by(username='shelved-test-user').first()
    if existing:
        return existing
    role = security_manager.find_role('Gamma')
    assert role is not None, 'dev 库无 Gamma 角色'
    user = security_manager.add_user(
        'shelved-test-user', 'shelved', 'check', 'shelved-test-user@example.com',
        role, 'shelved-check-pass')  # FAB 签名 (username, first, last, email, role, password)
    _created_user = user
    assert user and not isinstance(user, bool), 'add_user 失败（返回 %r）' % user
    return user


def _cleanup_non_admin_user():
    global _created_user
    if _created_user is not None:
        try:
            from myapp.models.model_log import Log
            Log.query.filter(Log.user_id == _created_user.id).delete()
            db.session.delete(_created_user)
            db.session.commit()
            _created_user = None
        except Exception as e:
            db.session.rollback()
            print('清理测试用户失败: %s' % e)


def scenario_gpu_clamp():
    user = _ensure_non_admin_user()
    from myapp.views.view_task import Task_ModelView_Api
    from myapp.models.model_job import Job_Template
    jt = db.session.query(Job_Template).order_by(Job_Template.id).first()
    assert jt is not None, 'dev 库无 job_template（先 myapp init 装种子）'
    project = db.session.query(Project).first()
    task_view = next(v for v in appbuilder_baseviews() if isinstance(v, Task_ModelView_Api))
    body = {
        'name': 'shelved-gpu-check-%d' % int(time.time()),
        'describe': 'GPU 收敛集成验证',
        'label': 'GPU 收敛集成验证',
        'project': project.id,
        'job_template': jt.id,
        'pipeline': _fixture_pipeline_id,
        'images': 'ccr.ccs.tencentyun.com/cube-studio/job-template:base',
        'resource_gpu': '20',
        'resource_memory': '2G',
        'resource_cpu': '2',
        'volume_mount': '/mnt',
        'node_selector': 'cpu=true,train=true',
    }
    with app.test_request_context('/task_modelview/api/', method='POST',
                                  data=json.dumps(body), content_type='application/json'):
        g.user = user
        resp = task_view.post()
        data = as_json(resp)
    # 无论 REST 校验层放行与否，只要 pre_add 走到（创建成功），GPU 必被收敛；失败则如实带错误全文
    assert data is not None, 'task POST 无响应'
    item_result = data.get('result') if isinstance(data, dict) else None
    item_result = item_result if isinstance(item_result, dict) else {}
    if data.get('status') == 0 and item_result.get('id'):
        _created_task_ids.append(item_result['id'])
        assert str(item_result.get('resource_gpu', '')).split('(')[0] == '8', ('GPU 未收敛: %s' % data)
    else:
        raise AssertionError('task POST 未成功（pre_add 前被校验层拒绝），响应: %s' % str(data)[:400])


def _cleanup_tasks():
    from myapp.models.model_job import Task
    for tid in _created_task_ids:
        task = db.session.query(Task).filter_by(id=tid).first()
        if task:
            db.session.delete(task)
    db.session.commit()


# ---------- section J priority PUT + CRD（用 fixture 任务流，dev 存量行全是 demo 禁改） ----------
def scenario_priority_put():
    from myapp.views.view_pipeline import Pipeline_ModelView_Api, make_workflow_yaml
    from myapp.models.model_job import Pipeline
    pid = _fixture_pipeline_id
    assert pid is not None, 'I0 fixture 未建'
    view = next(v for v in appbuilder_baseviews() if isinstance(v, Pipeline_ModelView_Api))
    with app.test_request_context('/pipeline_modelview/api/%s' % pid, method='PUT',
                                  data=json.dumps({'priority': 'low'}), content_type='application/json'):
        g.user = get_admin()
        resp = view.put(str(pid))
        data = as_json(resp)
    db.session.expire_all()
    updated = db.session.query(Pipeline).filter_by(id=pid).first()
    assert updated.priority == 'low', ('PUT 后 priority 未持久化: %s, resp: %s' % (updated.priority, str(data)[:300]))
    # 值域外 PUT 必须被拒（写入口校验 fail-fast）
    with app.test_request_context('/pipeline_modelview/api/%s' % pid, method='PUT',
                                  data=json.dumps({'priority': 'banana'}), content_type='application/json'):
        g.user = get_admin()
        resp_bad = view.put(str(pid))
        data_bad = as_json(resp_bad)
    db.session.expire_all()
    after_bad = db.session.query(Pipeline).filter_by(id=pid).first()
    assert after_bad.priority != 'banana', ('非法值被写入: %s' % after_bad.priority)
    if getattr(resp_bad, 'status_code', 200) == 200:
        raise AssertionError('非法值 PUT 未报错: %s' % str(data_bad)[:300])
    # CRD 断言（合法值 low → Argo priority 10）
    db.session.expire_all()
    updated = db.session.query(Pipeline).filter_by(id=pid).first()
    with app.app_context():
        crd = make_workflow_yaml(updated, {}, [], [], [])
    assert crd['spec']['priority'] == 10, crd['spec']


# ---------- section K 全部应用卡片 ----------
def scenario_model_all_card():
    from myapp.views.view_aihub import Aihub_Api
    view = next(v for v in appbuilder_baseviews() if isinstance(v, Aihub_Api))
    # list_ui_type 经 /_info 端点下发（merge_more_info 挂在 api_info 上，前端 ADUGTemplate 消费）
    with app.test_request_context('/model_market/all/api/_info', method='GET'):
        g.user = get_admin()
        resp = view.api_info()
        data = as_json(resp)
    assert data is not None and data.get('list_ui_type') == 'card', str(data)[:300]


# ---------- 清理 ----------
def cleanup():
    _cleanup_tasks()
    _cleanup_non_admin_user()
    _cleanup_pipeline_fixture()
    if sp_row is not None:
        sp = db.session.query(Service_Pipeline).filter_by(id=sp_id).first()
        if sp:
            db.session.delete(sp)
            db.session.commit()


if __name__ == '__main__':
    order = [
        ('A 菜单 model_observability 启用', scenario_menu_enabled),
        ('B 建流 fixture', scenario_create_sp),
        ('C config GET 契约', scenario_config_get),
        ('D config POST 合法', scenario_config_post_ok),
        ('E config POST 坏 body 拒绝', scenario_config_post_bad_body),
        ('F config POST 越权拒绝', scenario_config_post_forbidden),
        ('G web 入口 302 visionPlus', scenario_web_redirect),
        ('H 模板参数化路由注册', scenario_template_route_registered),
        ('I0 任务流 fixture', scenario_create_pipeline_fixture),
        ('I GPU 收敛（非 admin 建任务）', scenario_gpu_clamp),
        ('J priority PUT + CRD', scenario_priority_put),
        ('K 全部应用卡片', scenario_model_all_card),
    ]
    for name, fn in order:
        check(name, fn)
    cleanup()
    failed = [r for r in results if r[1] not in ('PASS', 'SKIPPED-需双账号')]
    print('\n===== 汇总 =====')
    for name, status, msg in results:
        print('%-30s %s %s' % (name, status, msg[:200] if msg else ''))
    print('PASS %d / FAIL %d / ERROR %d' % (
        sum(1 for r in results if r[1] == 'PASS'),
        sum(1 for r in results if r[1] == 'FAIL'),
        sum(1 for r in results if r[1] == 'ERROR')))
    sys.exit(1 if failed else 0)
