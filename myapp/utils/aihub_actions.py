"""AIHub 一键操作：开发（notebook）/ 微调（pipeline）/ 部署 web / 卸载 / 卡片登记。

模型应用本体（400+ 预训练模型的 app.py 与权重）不在仓库内，只有仓内存在真实 app.py 的应用
（如参考应用 aihub/deep-learning/app1）或已部署（images 非 xx 且 expand.status=online）才允许操作。
"""
import datetime
import json
import re

from myapp import conf, db
from myapp.models.model_aihub import Aihub
from myapp.models.model_job import Images, Job_Template, Pipeline, Repository, Task
from myapp.models.model_notebook import Notebook
from myapp.models.model_team import Project, Project_User
from myapp.utils import aihub_deploy

DEFAULT_VOLUME_MOUNT = 'kubeflow-user-workspace(pvc):/mnt'


def _json_dict(value):
    if not value:
        return {}
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        raise ValueError('配置不是合法 JSON: %r' % value)
    return parsed if isinstance(parsed, dict) else {}


def _usable_image(aihub):
    image = (aihub.images or '').strip()
    if not image or image == 'xx':
        raise ValueError('AIHub 应用 %s 未配置可用镜像（images=%r）' % (aihub.name, aihub.images))
    return image


def resolve_project(user, aihub):
    """解析并校验应用所属项目组（expand.project，默认 public）。"""
    expand = _json_dict(aihub.expand)
    project_name = expand.get('project') or conf.get('AIHUB_DEFAULT_PROJECT', 'public')
    project = db.session.query(Project).filter_by(name=project_name, type='org').first()
    if not project:
        raise RuntimeError('项目组不存在: %s' % project_name)
    if not (user.is_admin() or db.session.query(Project_User).filter_by(
            project_id=project.id, user_id=user.id).first()):
        raise PermissionError('无项目组 %s 权限' % project_name)
    return project


def notebook_config(aihub):
    """解析 aihub.notebook 配置：镜像/资源/挂载/环境变量/初始文件。"""
    cfg = _json_dict(aihub.notebook)
    images = (cfg.get('images') or '').strip()
    if not images or images == 'xx':
        images = _usable_image(aihub)
    expand = dict(cfg.get('expand') or {})
    if cfg.get('root'):
        expand['root'] = cfg['root']
    expand['source'] = 'aihub'
    expand['aihub_name'] = aihub.name
    return {
        'images': images,
        'volume_mount': cfg.get('volume_mount', DEFAULT_VOLUME_MOUNT),
        'env': cfg.get('env', ''),
        'working_dir': cfg.get('working_dir', ''),
        'ide_type': cfg.get('ide_type', 'jupyter'),
        'resource_cpu': str(cfg.get('resource_cpu', '2')),
        'resource_memory': cfg.get('resource_memory', '4G'),
        'resource_gpu': str(cfg.get('resource_gpu', '0')),
        'node_selector': cfg.get('node_selector', 'cpu=true;notebook=true'),
        'describe': cfg.get('describe') or aihub.describe or aihub.label or aihub.name,
        'expand': expand,
    }


def create_notebook(aihub, user):
    """一键开发：按应用配置创建（或更新）在线开发 Notebook。"""
    project = resolve_project(user, aihub)
    cfg = notebook_config(aihub)
    name = 'aihub-%s' % aihub.name
    notebook = db.session.query(Notebook).filter_by(name=name).first()
    if notebook is None:
        notebook = Notebook(name=name)
        notebook.created_by_fk = user.id
    elif not user.is_admin() and notebook.created_by_fk not in (None, user.id):
        raise PermissionError('Notebook %s 属于其他用户，无权修改' % name)
    notebook.project_id = project.id
    notebook.describe = cfg['describe']
    notebook.namespace = conf.get('NOTEBOOK_NAMESPACE', 'jupyter')
    notebook.images = cfg['images']
    notebook.ide_type = cfg['ide_type']
    notebook.working_dir = cfg['working_dir']
    notebook.env = cfg['env']
    notebook.volume_mount = cfg['volume_mount']
    notebook.node_selector = cfg['node_selector']
    notebook.image_pull_policy = 'Always'
    notebook.resource_cpu = cfg['resource_cpu']
    notebook.resource_memory = cfg['resource_memory']
    notebook.resource_gpu = cfg['resource_gpu']
    notebook.expand = json.dumps(cfg['expand'], ensure_ascii=False)
    notebook.changed_by_fk = user.id
    if not notebook.id:
        db.session.add(notebook)
    db.session.commit()
    return notebook


def _field_schema(label, default='', require=0, describe='', field_type='str', choices=None):
    return {
        'type': field_type,
        'item_type': 'str',
        'label': label,
        'require': require,
        'choice': choices or [],
        'range': '',
        'default': default,
        'placeholder': '',
        'describe': describe or label,
        'editable': 1,
    }


def _get_or_create_job_template_project():
    project_name = conf.get('AIHUB_JOB_TEMPLATE_PROJECT', '模型服务化')
    project = db.session.query(Project).filter_by(name=project_name, type='job-template').first()
    if project is None:
        project = Project(name=project_name, describe='模型服务化', type='job-template', expand='{}')
        db.session.add(project)
        db.session.commit()
    return project


def _get_or_create_images(aihub, user):
    image_name = _usable_image(aihub)
    images = db.session.query(Images).filter_by(name=image_name).first()
    if images is None:
        repository = db.session.query(Repository).first()
        images = Images(
            name=image_name,
            describe='AIHub 应用镜像：%s' % (aihub.label or aihub.name),
            image_type='job-template',
            repository_id=repository.id if repository else None,
            gitpath=aihub.doc or '',
            expand='{}',
        )
        images.created_by_fk = user.id
        images.changed_by_fk = user.id
        db.session.add(images)
        db.session.commit()
    return images


def ensure_app_job_template(aihub, user, template_name, entrypoint, args_schema, describe):
    """为应用创建/更新任务模板（镜像、入口命令、启动参数 schema）。"""
    jt_project = _get_or_create_job_template_project()
    images = _get_or_create_images(aihub, user)
    template = db.session.query(Job_Template).filter_by(name=template_name).first()
    if template is None:
        template = Job_Template(name=template_name, version='Release')
    template.describe = describe
    template.project_id = jt_project.id
    template.images_id = images.id
    template.entrypoint = entrypoint
    template.workdir = ''
    template.volume_mount = ''
    template.accounts = ''
    template.env = ''
    template.args = json.dumps(args_schema, ensure_ascii=False)
    template.expand = json.dumps({'source': 'aihub', 'help_url': aihub.doc or ''}, ensure_ascii=False)
    template.changed_by_fk = user.id
    if not template.id:
        template.created_by_fk = user.id
        db.session.add(template)
    db.session.commit()
    return template


def _require_job_template(template_name):
    template = db.session.query(Job_Template).filter_by(name=template_name).first()
    if template is None:
        raise RuntimeError('缺少任务模板 %s，请先装载 init-job-template 种子（flask init）' % template_name)
    return template


def _train_inputs_schema(train_cfg):
    schema = {}
    for item in train_cfg.get('inputs', []) or []:
        name = item.get('name', '')
        if not name:
            raise ValueError('AIHub 应用的 train.inputs 缺少参数名: %r' % item)
        require = 1 if item.get('require') else 0
        schema[name] = _field_schema(
            label=item.get('label') or name,
            default=str(item.get('default', '')),
            require=require,
            describe=item.get('describe') or item.get('label') or name,
            field_type=item.get('type', 'str'),
            choices=item.get('choice') or [],
        )
    return schema


def create_train_pipeline(aihub, user):
    """一键微调：示例数据集下载 → 训练 → 模型注册 → 部署微调后模型。"""
    project = resolve_project(user, aihub)
    image = _usable_image(aihub)
    train_cfg = _json_dict(aihub.job_template)
    inference_cfg = _json_dict(aihub.inference)
    base_dir = '/mnt/{{creator}}/aihub/%s' % aihub.name
    dataset_dir = base_dir + '/dataset'
    model_dir = base_dir + '/model'
    version = (aihub.version or '').strip() or ('v' + datetime.date.today().strftime('%Y%m%d'))

    dataset_schema = {
        '参数': {
            '--save_dataset_dir': _field_schema('示例数据集目录', default=dataset_dir,
                                               describe='示例数据集下载/生成目录'),
        }
    }
    train_schema = {
        '参数': {
            '--save_dataset_dir': _field_schema('训练数据集目录', default=dataset_dir,
                                               describe='上游示例数据集输出目录'),
            '--save_model_dir': _field_schema('模型保存目录', default=model_dir, require=1,
                                             describe='训练产物保存目录'),
            '--epochs': _field_schema('训练轮数', default='1', describe='训练轮数'),
        }
    }
    for name, item in _train_inputs_schema(train_cfg).items():
        train_schema['参数'][name] = item

    dataset_tpl = ensure_app_job_template(
        aihub, user, 'aihub-%s-dataset' % aihub.name, 'python app.py dataset', dataset_schema,
        'AIHub 示例数据集下载：%s' % (aihub.label or aihub.name))
    train_tpl = ensure_app_job_template(
        aihub, user, 'aihub-%s-train' % aihub.name, 'python app.py train', train_schema,
        'AIHub 模型微调训练：%s' % (aihub.label or aihub.name))
    register_tpl = _require_job_template(conf.get('AIHUB_MODEL_REGISTER_TEMPLATE', 'model-register'))
    deploy_tpl = _require_job_template(conf.get('AIHUB_DEPLOY_TEMPLATE', 'deploy-service'))

    train_defaults = dict(train_cfg.get('args') or {})
    dataset_args = {'--save_dataset_dir': dataset_dir}
    train_args = {'--save_dataset_dir': dataset_dir, '--save_model_dir': model_dir}
    train_args.update({str(k): str(v) for k, v in train_defaults.items() if str(v) != ''})

    register_args = {
        '--project_name': project.name,
        '--model_name': aihub.name,
        '--model_version': version,
        '--model_path': model_dir,
        '--model_metric': '',
        '--describe': aihub.describe or aihub.label or aihub.name,
        '--framework': 'aihub',
        '--inference_framework': 'serving',
    }
    deploy_args = {
        '--project_name': project.name,
        '--service_type': 'serving',
        '--label': aihub.label or aihub.name,
        '--model_name': aihub.name,
        '--model_version': version,
        '--model_path': model_dir,
        '--images': image,
        '--command': 'python app.py web --save_model_dir $model_path',
        '--ports': '80',
        '--replicas': '1',
        '--resource_cpu': str(inference_cfg.get('resource_cpu', '2')),
        '--resource_memory': inference_cfg.get('resource_memory', '4G'),
        '--resource_gpu': str(inference_cfg.get('resource_gpu', '0')),
        '--volume_mount': DEFAULT_VOLUME_MOUNT,
    }

    pipeline_name = 'aihub-%s-%s' % (aihub.name, user.username)
    pipeline = db.session.query(Pipeline).filter_by(name=pipeline_name).first()
    if pipeline is None:
        pipeline = Pipeline(name=pipeline_name, project_id=project.id,
                            describe='AIHub 一键微调：%s' % (aihub.label or aihub.name))
        db.session.add(pipeline)
        db.session.commit()
    else:
        db.session.query(Task).filter_by(pipeline_id=pipeline.id).delete(synchronize_session=False)
        db.session.commit()
    pipeline.describe = 'AIHub 一键微调：%s' % (aihub.label or aihub.name)
    pipeline.namespace = conf.get('PIPELINE_NAMESPACE', 'pipeline')
    pipeline.schedule_type = 'once'
    pipeline.dag_json = json.dumps({
        'dataset': {'upstream': []},
        'train': {'upstream': ['dataset']},
        'model-register': {'upstream': ['train']},
        'deploy-service': {'upstream': ['model-register']},
    }, ensure_ascii=False)
    pipeline.expand = json.dumps([
        {'id': 'dataset', 'data': {'name': 'dataset', 'label': '示例数据集下载'}, 'position': {'x': 200, 'y': 200}},
        {'id': 'train', 'data': {'name': 'train', 'label': '模型微调训练'}, 'position': {'x': 500, 'y': 200}},
        {'id': 'model-register', 'data': {'name': 'model-register', 'label': '注册模型'}, 'position': {'x': 800, 'y': 200}},
        {'id': 'deploy-service', 'data': {'name': 'deploy-service', 'label': '部署微调后模型'}, 'position': {'x': 1100, 'y': 200}},
    ], ensure_ascii=False)
    pipeline.changed_by_fk = user.id
    db.session.commit()

    train_cpu = str(train_cfg.get('resource_cpu', '2'))
    train_memory = train_cfg.get('resource_memory', '4G')
    train_gpu = str(train_cfg.get('resource_gpu', '0'))
    tasks = [
        Task(name='dataset', label='示例数据集下载', pipeline_id=pipeline.id, job_template_id=dataset_tpl.id,
             namespace=pipeline.namespace, args=json.dumps(dataset_args, ensure_ascii=False),
             volume_mount=DEFAULT_VOLUME_MOUNT, resource_cpu='2', resource_memory='2G', resource_gpu='0',
             timeout=3600, retry=0),
        Task(name='train', label='模型微调训练', pipeline_id=pipeline.id, job_template_id=train_tpl.id,
             namespace=pipeline.namespace, args=json.dumps(train_args, ensure_ascii=False),
             volume_mount=DEFAULT_VOLUME_MOUNT, resource_cpu=train_cpu, resource_memory=train_memory,
             resource_gpu=train_gpu, timeout=3600, retry=0),
        Task(name='model-register', label='注册模型', pipeline_id=pipeline.id, job_template_id=register_tpl.id,
             namespace=pipeline.namespace, args=json.dumps(register_args, ensure_ascii=False),
             volume_mount=DEFAULT_VOLUME_MOUNT, resource_cpu='2', resource_memory='2G', resource_gpu='0',
             timeout=1800, retry=0),
        Task(name='deploy-service', label='部署微调后模型', pipeline_id=pipeline.id, job_template_id=deploy_tpl.id,
             namespace=pipeline.namespace, args=json.dumps(deploy_args, ensure_ascii=False),
             volume_mount=DEFAULT_VOLUME_MOUNT, resource_cpu='2', resource_memory='2G', resource_gpu='0',
             timeout=3600, retry=0),
    ]
    for task in tasks:
        db.session.add(task)
    db.session.commit()
    return pipeline


def deploy_web(aihub, user):
    """一键部署 web：k8s Deployment/Service/VirtualService，expand.status 置 online。"""
    resolve_project(user, aihub)
    result = aihub_deploy.deploy_aihub(aihub, user)
    expand = _json_dict(aihub.expand)
    expand['status'] = 'online'
    expand['deploy_host'] = result['host']
    aihub.expand = json.dumps(expand, ensure_ascii=False)
    db.session.commit()
    return result


def uninstall_web(aihub, user):
    """卸载 web：删除 k8s 资源，expand.status 置 offline。"""
    resolve_project(user, aihub)
    result = aihub_deploy.uninstall_aihub(aihub)
    expand = _json_dict(aihub.expand)
    expand['status'] = 'offline'
    aihub.expand = json.dumps(expand, ensure_ascii=False)
    db.session.commit()
    return result


def web_url(aihub):
    """体验入口：已部署 → 网关路径 /gradio/aihub/<name>/；未部署但有文档 → 文档页。"""
    if aihub.deployed:
        return '/gradio/aihub/%s/' % aihub.name
    if aihub.doc:
        return aihub.doc
    raise ValueError('AIHub 应用 %s 尚未部署，请先部署 web' % aihub.name)


def pod_search_url(name=None):
    cluster = aihub_deploy.default_cluster()
    namespace = conf.get('AIHUB_NAMESPACE', 'aihub')
    return '/k8s/web/search/%s/%s/%s' % (cluster.get('NAME', ''), namespace, name or '*')


def upsert_aihub_card(data, session=None):
    """按 uuid 新增/更新 aihub 卡片（CLI 种子装载与 /register 接口共用的唯一入口）。"""
    session = session or db.session
    name = (data.get('name') or '').strip()
    label = (data.get('label') or '').strip()
    describe = (data.get('describe') or label).strip()
    uuid = (data.get('uuid') or '').strip()
    if not (name and label and describe and uuid):
        raise ValueError('aihub 卡片缺少 name/label/describe/uuid: %r' % data.get('name'))
    aihub = session.query(Aihub).filter_by(uuid=uuid).first()
    if aihub is None:
        aihub = Aihub()
    doc = data.get('doc', '') or ''
    aihub.doc = doc if re.match(r'^http', doc) else (conf.get('GIT_URL', '').strip('/') + doc)
    aihub.name = name
    aihub.label = label
    aihub.describe = describe
    aihub.field = data.get('field', '')
    aihub.scenes = data.get('scenes', '')
    aihub.type = data.get('type', '')
    aihub.pic = data.get('pic', '')
    aihub.status = data.get('status', '')
    aihub.uuid = uuid
    aihub.images = data.get('images', '')
    aihub.version = data.get('version', '')
    aihub.dataset = json.dumps(data.get('dataset', {}), indent=4, ensure_ascii=False)
    aihub.notebook = json.dumps(data.get('notebook', {}), indent=4, ensure_ascii=False)
    aihub.job_template = json.dumps(data.get('train', {}), indent=4, ensure_ascii=False)
    aihub.pre_train_model = json.dumps(data.get('pre_train_model', {}), indent=4, ensure_ascii=False)
    aihub.inference = json.dumps(data.get('inference', {}), indent=4, ensure_ascii=False)
    aihub.service = json.dumps(data.get('service', {}), indent=4, ensure_ascii=False)
    try:
        aihub.hot = int(float(data.get('hot', '0') or 0))
        aihub.price = int(float(data.get('price', '0') or 0))
    except (TypeError, ValueError):
        raise ValueError('aihub 卡片 hot/price 必须为数字: %r/%r' % (data.get('hot'), data.get('price')))
    aihub.source = data.get('source', '')
    if not aihub.id:
        session.add(aihub)
    session.commit()
    return aihub
