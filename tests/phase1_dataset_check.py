"""Phase 1 数据集档集成验证脚本。

在应用上下文内直接调用视图方法（同一函数体即真实调用链），覆盖：
上传落盘、后缀白名单、一键探索（真实列统计/预览）、非表格数据集明确报错、preview 真实化。
运行方式：bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/phase1_dataset_check.py'
（MYSQL_SERVICE 由 phase1_env 按 run.sh 同口径构造）
"""
import io
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, db
from myapp.models.model_dataset import Dataset
from myapp.models.model_train_model import Training_Model
from myapp.security import MyUser
from myapp.views.view_dataset import Dataset_ModelView_Api
from myapp.views.view_train_model import Training_Model_ModelView_Api

STATIC_ROOT = os.path.join(app.root_path, 'static')
CSV_CONTENT = b'id,name,score\n1,alpha,10\n2,beta,\n3,gamma,30\n'

results = []


def check(name, fn):
    try:
        fn()
        results.append((name, 'PASS', ''))
    except AssertionError as e:
        results.append((name, 'FAIL', str(e)))
    except Exception:
        results.append((name, 'ERROR', traceback.format_exc()))


def as_json(response):
    return response.get_json() if hasattr(response, 'get_json') else response


def make_request(**kwargs):
    return app.test_request_context('/dataset_modelview/api/', **kwargs)


def get_admin():
    return db.session.query(MyUser).filter_by(username='admin').first()


uploaded_paths = []
dataset_ids = []
model_ids = []


def scenario_upload_ok():
    with make_request(method='POST', data={'file': (io.BytesIO(CSV_CONTENT), 'phase1-demo.csv')}):
        from flask import g
        g.user = get_admin()
        res = as_json(Dataset_ModelView_Api.upload_file(None))
    assert res['status'] == 0, res
    path = res['result']['path']
    uploaded_paths.append(path)
    local = os.path.join(STATIC_ROOT, path.lstrip('/'))
    assert path.startswith('/mnt/admin/dataset-upload/'), path
    assert os.path.exists(local), local
    assert os.path.getsize(local) == len(CSV_CONTENT)


def scenario_upload_rejects_html():
    with make_request(method='POST', data={'file': (io.BytesIO(b'<html/>'), 'bad.html')}):
        from flask import g
        g.user = get_admin()
        res = Dataset_ModelView_Api.upload_file(None)
    assert res.status_code == 400, res.status_code
    assert as_json(res)['status'] == 1


def _create_dataset(name, path):
    dataset = Dataset(name=name, label=name, version='latest', path=path, owner='*',
                      describe='phase1 集成验证', created_by_fk=1, changed_by_fk=1)
    db.session.add(dataset)
    db.session.commit()
    dataset_ids.append(dataset.id)
    return dataset


def scenario_explore_real_profile():
    with make_request(method='GET', query_string={'rows': 2}):
        from flask import g
        g.user = get_admin()
        dataset = db.session.query(Dataset).filter_by(id=dataset_ids[0]).first()
        res = as_json(Dataset_ModelView_Api.explore(None, str(dataset.id)))
    assert res['status'] == 0, res
    result = res['result']
    assert result['shape'] == {'rows': 3, 'columns': 3}, result['shape']
    columns = {c['name']: c for c in result['columns']}
    assert columns['score']['stats'] is not None and columns['score']['stats']['mean'] == 20.0, columns['score']
    assert sum(tv['count'] for tv in columns['name']['top_values']) == 3, columns['name']
    assert result['head'][0]['row']['id'] == 1, result['head'][0]


def scenario_explore_non_table_dataset():
    zip_path = os.path.join(STATIC_ROOT, 'mnt/admin/dataset-upload/phase1-demo.zip')
    with open(zip_path, 'wb') as f:
        f.write(b'fake-zip')
    uploaded_paths.append('/mnt/admin/dataset-upload/phase1-demo.zip')
    dataset = _create_dataset('phase1-zip', '/mnt/admin/dataset-upload/phase1-demo.zip')
    with make_request(method='GET'):
        from flask import g
        g.user = get_admin()
        res = as_json(Dataset_ModelView_Api.explore(None, str(dataset.id)))
    assert res['status'] == 1, res
    assert '未找到可读表格文件' in res['message'], res['message']


def scenario_preview_real_rows():
    with make_request(method='GET') as ctx:
        from flask import g, request
        request.view_args = {'dataset_name': 'phase1-explore'}
        g.user = get_admin()
        res = as_json(Dataset_ModelView_Api.preview(None))
    assert res['rows'], res
    row = res['rows'][0]
    assert set(row['row'].keys()) == {'id', 'name', 'score'}, row
    assert row['row']['id'] == 1 and row['row']['name'] == 'alpha', row
    assert row['truncated_cells'] == [], row


def _pre_add_dataset(view_cls, **kwargs):
    """按 API post 同路径调用 pre_add（BUG-005 后 pre_add 调 self._assert_dataset_unique，需实例）"""
    item = Dataset(**kwargs)
    with make_request(method='POST'):
        from flask import g
        g.user = get_admin()
        view_cls().pre_add(item)
    return item


def scenario_pre_add_keeps_existing_path():
    # issue #2：dev 宿主机 /mnt 上传产物路径应被保留（原硬编码 /home/myapp/myapp/static 在宿主失效被静默剔除）
    path = uploaded_paths[0]
    item = _pre_add_dataset(Dataset_ModelView_Api, name='phase1-keep', label='keep',
                            version='latest', path=path, owner='*', describe='x', features='{}')
    assert path in (item.path or '').split('\n'), item.path


def scenario_pre_add_strips_missing_path():
    item = _pre_add_dataset(Dataset_ModelView_Api, name='phase1-missing', label='m',
                            version='latest', path='/mnt/nobody/not-exist.csv', owner='*',
                            describe='x', features='{}')
    assert (item.path or '').strip() == '', item.path


def scenario_dup_dataset_rejected():
    _create_dataset('phase1-dupds', uploaded_paths[0])
    item = Dataset(name='phase1-dupds', label='x', version='latest', path=uploaded_paths[0],
                   owner='*', describe='x', features='{}')
    with make_request(method='POST'):
        from flask import g
        g.user = get_admin()
        try:
            Dataset_ModelView_Api().pre_add(item)
        except RuntimeError as e:
            assert '同名同版本数据集已存在' in str(e), e
            return
    raise AssertionError('同名同版本数据集未被拒绝')


def scenario_dup_model_rejected():
    existing = Training_Model(name='phase1-dupmodel', version='v1', run_id='phase1-run-1')
    db.session.add(existing)
    db.session.commit()
    model_ids.append(existing.id)
    item = Training_Model(name='phase1-dupmodel', version='v1', run_id='phase1-run-2')
    with make_request(method='POST'):
        from flask import g
        g.user = get_admin()
        try:
            Training_Model_ModelView_Api().pre_add(item)
        except RuntimeError as e:
            assert '同名同版本模型已存在' in str(e), e
            return
    raise AssertionError('同名同版本模型未被拒绝')


def cleanup():
    # 删除验证产生的数据集记录与上传文件，保持 dev 环境干净
    for dataset_id in dataset_ids:
        dataset = db.session.query(Dataset).filter_by(id=dataset_id).first()
        if dataset:
            db.session.delete(dataset)
    for model_id in model_ids:
        model = db.session.query(Training_Model).filter_by(id=model_id).first()
        if model:
            db.session.delete(model)
    db.session.commit()
    for path in uploaded_paths:
        local = os.path.join(STATIC_ROOT, path.lstrip('/'))
        if os.path.exists(local):
            os.remove(local)


def main():
    with app.app_context():
        check('上传成功并落盘到 /mnt/<user>/dataset-upload/', scenario_upload_ok)
        check('上传拒绝 html 后缀（白名单）', scenario_upload_rejects_html)
        if uploaded_paths:
            # 用上传产物建数据集，供 explore/preview 场景消费
            _create_dataset('phase1-explore', uploaded_paths[0])
            check('explore 返回真实列统计与预览', scenario_explore_real_profile)
            check('explore 对非表格数据集明确报错', scenario_explore_non_table_dataset)
            check('preview 按 name 返回真实行', scenario_preview_real_rows)
        if uploaded_paths:
            check('pre_add 保留上传产物路径（issue #2）', scenario_pre_add_keeps_existing_path)
            check('pre_add 剔除不存在的 /mnt 路径', scenario_pre_add_strips_missing_path)
            check('同名同版本数据集拒绝（issue #3）', scenario_dup_dataset_rejected)
        check('同名同版本模型拒绝（issue #3）', scenario_dup_model_rejected)
        cleanup()
    failed = [r for r in results if r[1] != 'PASS']
    for name, status, detail in results:
        print('%s  %s' % (status, name))
        if detail:
            print('      %s' % detail[:600])
    print('\n结果: %d 通过 / %d 失败' % (len(results) - len(failed), len(failed)))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
