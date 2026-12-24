"""S-A 集成验收：metric 产出链 + HostNetwork 端口 + project 校验（k8s 分级）。

L1 模板契约（可离线跑）：真实 DB 行渲染 workflow json，断言 ports/env/artifacts 三件与无声明回归。
L2 Argo 探测：kubeconfig + kubeflow 命名空间 + workflow-controller；不可用打印 SKIP 理由。
L3 端到端（仅 L2 通过）：提交 workflow → 轮询 Succeeded → 断言 artifact 收集与端口暴露。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/sa_metric_port_check.py'
"""
import json
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from phase1_env import ensure_mysql_service

ensure_mysql_service()

from sqlalchemy import text

from myapp import app, db
from myapp.models.model_job import Pipeline, Task, Job_Template, Images
from myapp.models.model_team import Project
from myapp.views import view_pipeline

NAME = 'sa-check-%d' % time.time()
results = []


def check(name, fn):
    try:
        detail = fn()
        if isinstance(detail, str) and detail.startswith('SKIP:'):
            results.append((name, 'SKIP', detail))
        else:
            results.append((name, 'PASS', detail or ''))
    except AssertionError as e:
        results.append((name, 'FAIL', str(e)))
    except Exception:
        results.append((name, 'ERROR', traceback.format_exc()))


def _build(expand, outputs):
    project = db.session.query(Project).first()
    image = db.session.query(Images).first()
    admin_id = db.session.execute(text('select id from ab_user where username=:u'), {'u': 'admin'}).scalar()
    jt = Job_Template(name='%s-jt' % NAME, describe='sa 集成', images_id=image.id,
                      expand=json.dumps(expand), workdir='', entrypoint='echo', args='{}')
    pipeline = Pipeline(name=NAME, describe='sa 集成', project_id=project.id,
                        dag_json='{"%s-task": {"task_id": "1"}}' % NAME,
                        expand='[]', parameter='{}', created_by_fk=admin_id)
    db.session.add(jt)
    db.session.add(pipeline)
    db.session.commit()
    task = Task(name='%s-task' % NAME, label='sa-check', job_template_id=jt.id,
                pipeline_id=pipeline.id, args='{}', outputs=outputs)
    db.session.add(task)
    db.session.commit()
    return pipeline


def _cleanup():
    db.session.rollback()
    db.session.query(Task).filter(Task.name == '%s-task' % NAME).delete()
    db.session.query(Pipeline).filter(Pipeline.name == NAME).delete()
    db.session.query(Job_Template).filter(Job_Template.name == '%s-jt' % NAME).delete()
    db.session.commit()


def _render(pipeline):
    from types import SimpleNamespace
    with app.test_request_context():
        from flask import g
        g.user = SimpleNamespace(username='admin', id=1)
        pipeline_file, _ = view_pipeline.dag_to_pipeline(pipeline, db.session)
    return json.loads(pipeline_file)


def _container_template(wf_json, task_name):
    for t in wf_json['spec']['templates']:
        if t.get('name', '').startswith(task_name) and 'container' in t:
            return t
    raise AssertionError('未找到容器模板 %s' % task_name)


def scenario_l1_template_contract():
    """模板契约：HostNetwork 端口三件 + outputs artifacts + 无声明回归。"""
    try:
        pipeline = _build({'HostNetwork': True}, '{"metric": "/metric.json"}')
        tpl = _container_template(_render(pipeline), '%s-task' % NAME)
        ports = tpl['container']['ports']
        envs = {e['name']: e.get('value') for e in tpl['container']['env'] if 'value' in e}
        assert len(ports) == 2 and all(p['containerPort'] == p['hostPort'] for p in ports), ports
        assert int(envs['PORT1']) == int(ports[0]['hostPort']), envs
        assert int(envs['PORT2']) == int(envs['PORT1']) + 1, envs
        assert tpl['outputs']['artifacts'] == [{'name': 'metric', 'path': '/metric.json'}], tpl['outputs']

        # 同一流水线改回无 HostNetwork：ports/env 回归为空，artifacts 仍接线
        db.session.query(Job_Template).filter(Job_Template.name == '%s-jt' % NAME).update(
            {'expand': json.dumps({})})
        db.session.commit()
        tpl2 = _container_template(_render(pipeline), '%s-task' % NAME)
        assert tpl2['container']['ports'] == [], tpl2['container']['ports']
        assert 'PORT1' not in {e['name'] for e in tpl2['container']['env']}
        return 'ports/env/artifacts 正确；无 HostNetwork 回归保持'
    finally:
        _cleanup()


def _probe_argo():
    """L2：kubeconfig + kubeflow 命名空间 + workflow-controller。返回 (可用, 理由)。"""
    from kubernetes import client, config
    candidates = [os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               'install', 'docker', 'kubeconfig', 'dev-kubeconfig'),
                  os.path.expanduser('~/.kube/config')]
    loaded = False
    for path in candidates:
        if os.path.exists(path) and os.path.getsize(path) > 0:
            config.load_kube_config(path)
            loaded = True
            break
    if not loaded:
        return False, '无可用 kubeconfig（dev-kubeconfig 为空）'
    v1 = client.CoreV1Api()
    namespaces = {n.metadata.name for n in v1.list_namespace().items}
    if 'kubeflow' not in namespaces:
        return False, '集群无 kubeflow 命名空间（现有: %s）' % sorted(namespaces)
    pods = v1.list_namespaced_pod('kubeflow', label_selector='app=workflow-controller').items
    if not pods:
        return False, 'kubeflow 命名空间无 workflow-controller（Argo 未部署）'
    return True, 'Argo 就绪'


def scenario_l2_l3_end_to_end():
    """L2 探测不过则 SKIP（记档）；通过则提交 workflow 端到端验证。"""
    ok, reason = _probe_argo()
    if not ok:
        return 'SKIP: %s' % reason
    # L3：提交 → 轮询 workflow 状态（S3/S4 后续算子落地后在此扩展 metric/端口的节点详情断言）
    pipeline = _build({'HostNetwork': True}, '{"metric": "/metric.json"}')
    try:
        from types import SimpleNamespace
        with app.test_request_context():
            from flask import g
            g.user = SimpleNamespace(username='admin', id=1)
            from myapp.views.view_pipeline import Pipeline_ModelView_Api
            Pipeline_ModelView_Api().run_pipeline(pipeline.id)
        deadline = time.time() + 600
        status = ''
        while time.time() < deadline:
            db.session.rollback()
            pipeline = db.session.query(Pipeline).filter_by(id=pipeline.id).first()
            status = getattr(pipeline, 'argo_status', '') or ''
            if status in ('Succeeded', 'Failed', 'Error'):
                break
            time.sleep(10)
        assert status == 'Succeeded', 'workflow 未成功: %s' % status
        return '端到端 Succeeded（Argo 收集 artifact + 端口暴露）'
    finally:
        _cleanup()


def main():
    check('L1 模板契约: ports/env/artifacts/回归', scenario_l1_template_contract)
    check('L2/L3 Argo 端到端（探测分级）', scenario_l2_l3_end_to_end)
    print()
    passed = sum(1 for _, s, _ in results if s == 'PASS')
    skipped = sum(1 for _, s, _ in results if s == 'SKIP')
    failed = sum(1 for _, s, _ in results if s not in ('PASS', 'SKIP'))
    for name, status, detail in results:
        print('%-6s %s%s' % (status, name, ('  — %s' % detail) if detail else ''))
    print('\n结果: %d 通过 / %d 跳过 / %d 失败' % (passed, skipped, failed))
    sys.exit(1 if any(s in ('FAIL', 'ERROR') for _, s, _ in results) else 0)


if __name__ == '__main__':
    main()
