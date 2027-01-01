"""自动学习（AutoML）平台胶水。

训练、调参、选模由 FLAML（MIT，job-template/job/automl 算子内）完成，平台侧只做：
- 场景模板（FLAML task/metric/estimator_list 与资源模板）
- 训练数据上传落盘（/mnt/<用户>/automl/<名称>/data/）
- 提交「训练 → 部署」流水线任务（pipeline/job）
- 读取 FLAML 产出的 metrics.json 做结果展示
"""
import datetime
import json
import os
import re

from myapp import app, conf, db
from myapp.models.model_job import Job_Template, Pipeline, Task
from myapp.models.model_team import Project, Project_User
from myapp.security import MyUser
from myapp.utils import dataset_files

# 每个场景对应一组 FLAML 任务类型/优化指标/默认搜索预算/候选学习器（FLAML estimator_list 名称）
AUTOML_SCENES = {
    'tabular_classification': {
        'label': '表格分类',
        'describe': '表格数据分类：FLAML 自动选模与超参搜索（lgbm/xgboost/rf 等）',
        'task': 'classification',
        'metric': 'accuracy',
        'time_budget': 60,
        'estimator_list': ['lgbm', 'xgboost', 'rf', 'extra_tree', 'lrl1'],
        'resource_cpu': '2',
        'resource_memory': '4G',
        'resource_gpu': '0',
    },
    'tabular_regression': {
        'label': '表格回归',
        'describe': '表格数据回归：FLAML 自动选模与超参搜索（lgbm/xgboost/rf 等）',
        'task': 'regression',
        'metric': 'r2',
        'time_budget': 60,
        'estimator_list': ['lgbm', 'xgboost', 'rf', 'extra_tree', 'lrl1'],
        'resource_cpu': '2',
        'resource_memory': '4G',
        'resource_gpu': '0',
    },
}

_NAME_RE = re.compile(r'^[a-z0-9][a-z0-9-]{0,53}$')
_TABLE_SUFFIXES = {'.csv', '.tsv'}


def get_scene(scene):
    if scene not in AUTOML_SCENES:
        raise ValueError('不支持的自动学习场景: %s（可选：%s）' % (scene, ','.join(AUTOML_SCENES)))
    return AUTOML_SCENES[scene]


def scene_list():
    return [dict(value=key, **cfg) for key, cfg in AUTOML_SCENES.items()]


def validate_name(name):
    if not name or not _NAME_RE.match(name):
        raise ValueError('自动学习名称只允许小写字母/数字/中划线，长度 1-54: %r' % name)


def _username(record):
    if getattr(record, 'created_by', None) is not None and getattr(record.created_by, 'username', ''):
        return record.created_by.username
    user = db.session.query(MyUser).filter_by(id=record.user_id).first()
    if not user:
        raise ValueError('自动学习记录缺少创建用户: %s' % record.user_id)
    return user.username


def default_model_dir(record):
    return '/mnt/%s/automl/%s/model' % (_username(record), record.name)


def user_has_project_permission(user, project):
    if user.is_admin():
        return True
    return db.session.query(Project_User).filter_by(
        project_id=project.id, user_id=user.id).first() is not None


def upload_data(record, file_storage, max_mb=None):
    """把上传的 CSV/TSV 落到 /mnt/<用户>/automl/<名称>/data/，返回虚拟路径。"""
    if not file_storage or not file_storage.filename:
        raise ValueError('缺少上传文件字段 file')
    suffix = os.path.splitext(file_storage.filename)[1].lower()
    if suffix not in _TABLE_SUFFIXES:
        raise ValueError('自动学习训练数据仅支持 CSV/TSV: %s' % file_storage.filename)
    filename = dataset_files.clean_upload_filename(file_storage.filename)
    virtual = '/mnt/%s/automl/%s/data/%s' % (_username(record), record.name, filename)
    static_root = os.path.join(app.root_path, 'static')
    local_path = dataset_files.resolve_local_path(virtual, static_root)
    max_mb = max_mb or int(conf.get('AUTOML_UPLOAD_MAX_MB', 200))
    dataset_files.save_upload_stream(file_storage.stream, local_path, max_mb * 1024 * 1024)
    record.dataset_path = virtual
    record.status = 'data_uploaded'
    db.session.commit()
    return virtual


def build_train_args(record, scene=None):
    """生成 FLAML 训练算子的启动参数（键带 -- 前缀，与 template 参数名一致）。"""
    scene = scene or get_scene(record.scene)
    return {
        '--name': record.name,
        '--scene': record.scene,
        '--train_data': record.dataset_path,
        '--label_column': record.label_column or '',
        '--model_dir': record.model_path or default_model_dir(record),
        '--metric': record.metric or scene['metric'],
        '--time_budget': str(record.time_budget or scene['time_budget']),
        '--estimator_list': ','.join(scene['estimator_list']),
        '--seed': '42',
    }


def _model_version(record):
    created = getattr(record, 'created_on', None) or datetime.datetime.now()
    return 'v%s.%s' % (created.strftime('%Y%m%d'), record.id)


def build_deploy_args(record, scene=None, project=None):
    """生成 deploy-service 部署参数：复用平台推理服务链路暴露 FastAPI 服务。"""
    scene = scene or get_scene(record.scene)
    project = project or getattr(record, 'project', None)
    if project is None:
        project = db.session.query(Project).filter_by(id=record.project_id).first()
    if project is None:
        raise ValueError('项目组不存在: %s' % record.project_id)
    return {
        '--project_name': project.name,
        '--service_type': 'serving',
        '--label': record.label or record.name,
        '--model_name': record.name,
        '--model_version': _model_version(record),
        '--model_path': record.model_path,
        '--images': conf.get('AUTOML_IMAGE', 'ccr.ccs.tencentyun.com/cube-studio/automl:20270101'),
        '--command': 'python server.py --model_path $model_path --port 80',
        '--ports': '80',
        '--replicas': '1',
        '--resource_cpu': scene['resource_cpu'],
        '--resource_memory': scene['resource_memory'],
        '--resource_gpu': scene['resource_gpu'],
        '--volume_mount': 'kubeflow-user-workspace(pvc):/mnt',
    }


def _require_job_template(name):
    template = db.session.query(Job_Template).filter_by(name=name).first()
    if not template:
        raise RuntimeError('缺少任务模板 %s，请先装载 init-job-template 种子（flask init）' % name)
    return template


def create_pipeline(record, user):
    """提交「训练 → 部署」流水线；返回 Pipeline。"""
    scene = get_scene(record.scene)
    validate_name(record.name)
    if not (record.dataset_path or '').strip():
        raise ValueError('请先上传训练数据（CSV/TSV）')
    if not (record.label_column or '').strip():
        raise ValueError('缺少标签列 label_column')

    project = getattr(record, 'project', None) or db.session.query(Project).filter_by(id=record.project_id).first()
    if not project or project.type != 'org':
        raise ValueError('项目组不存在: %s' % record.project_id)
    if not user_has_project_permission(user, project):
        raise PermissionError('无项目组 %s 权限' % project.name)

    train_template = _require_job_template(conf.get('AUTOML_TRAIN_TEMPLATE', 'automl-train'))
    deploy_template = _require_job_template(conf.get('AUTOML_DEPLOY_TEMPLATE', 'deploy-service'))

    record.model_path = record.model_path or default_model_dir(record)
    pipeline_name = 'automl-%s-%s' % (record.name, user.username)
    pipeline = db.session.query(Pipeline).filter_by(name=pipeline_name).first()
    if pipeline is None:
        pipeline = Pipeline(name=pipeline_name, project_id=project.id, describe='自动学习：%s' % (record.label or record.name))
        db.session.add(pipeline)
        db.session.commit()
    else:
        db.session.query(Task).filter_by(pipeline_id=pipeline.id).delete(synchronize_session=False)
        db.session.commit()

    pipeline.describe = '自动学习：%s' % (record.label or record.name)
    pipeline.namespace = conf.get('PIPELINE_NAMESPACE', 'pipeline')
    pipeline.schedule_type = 'once'
    pipeline.expand = json.dumps([
        {'id': 'train', 'data': {'name': 'train', 'label': '自动学习训练'}, 'position': {'x': 300, 'y': 200}},
        {'id': 'deploy', 'data': {'name': 'deploy', 'label': '自动部署'}, 'position': {'x': 700, 'y': 200}},
    ], ensure_ascii=False)
    pipeline.dag_json = json.dumps({
        'train': {'upstream': []},
        'deploy': {'upstream': ['train']},
    }, ensure_ascii=False)
    db.session.commit()

    train_task = Task(
        name='train', label='自动学习训练', pipeline_id=pipeline.id, job_template_id=train_template.id,
        namespace=conf.get('PIPELINE_NAMESPACE', 'pipeline'),
        args=json.dumps(build_train_args(record, scene), ensure_ascii=False),
        volume_mount='kubeflow-user-workspace(pvc):/mnt',
        resource_cpu=scene['resource_cpu'], resource_memory=scene['resource_memory'], resource_gpu=scene['resource_gpu'],
        timeout=int(record.time_budget or scene['time_budget']) + 1800, retry=0,
    )
    deploy_task = Task(
        name='deploy', label='自动部署', pipeline_id=pipeline.id, job_template_id=deploy_template.id,
        namespace=conf.get('PIPELINE_NAMESPACE', 'pipeline'),
        args=json.dumps(build_deploy_args(record, scene, project=project), ensure_ascii=False),
        volume_mount='kubeflow-user-workspace(pvc):/mnt',
        resource_cpu='2', resource_memory='2G', resource_gpu='0',
        timeout=3600, retry=0,
    )
    db.session.add(train_task)
    db.session.add(deploy_task)
    record.pipeline_id = pipeline.id
    record.status = 'submitted'
    db.session.commit()
    return pipeline


def read_metrics(record):
    """读取 FLAML 算子写入 <model_path>/metrics.json 的训练结果。"""
    if not (record.model_path or '').strip():
        raise FileNotFoundError('尚未提交训练，无模型输出目录')
    static_root = os.path.join(app.root_path, 'static')
    virtual = record.model_path.rstrip('/') + '/metrics.json'
    local_path = dataset_files.resolve_local_path(virtual, static_root)
    if not os.path.exists(local_path):
        raise FileNotFoundError('训练尚未产出结果：%s' % virtual)
    with open(local_path, encoding='utf-8') as f:
        return json.load(f)


def pipeline_status(record):
    """按关联流水线的 Argo Workflow 状态展示自动学习进度。"""
    if not record.pipeline_id:
        return record.status or 'created'
    pipeline = db.session.query(Pipeline).filter_by(id=record.pipeline_id).first()
    if not pipeline:
        return record.status or 'created'
    return pipeline.status
