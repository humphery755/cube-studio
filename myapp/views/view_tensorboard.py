"""TensorBoard 视图（L48-11）：/tensorboard_modelview/api。

为 notebook / workflow 的日志目录启动/停止/查询 TensorBoard 服务：
- POST /start/<source_type>/<int:source_id>   body: {logdir}
- POST /stop/<source_type>/<int:source_id>
- GET  /status/<source_type>/<int:source_id>
权限：admin 或资源归属者本人；日志目录限定在该用户的 /mnt/<username> 下。
"""
from flask import g, jsonify, request
from flask_appbuilder.baseviews import expose_api
from flask_babel import lazy_gettext as _

from myapp import appbuilder, conf, db
from myapp.models.model_job import Workflow
from myapp.models.model_notebook import Notebook
from myapp.utils import tensorboard as tb_util

from .baseFormApi import MyappFormRestApi

SOURCE_TYPES = ('notebook', 'workflow')


def _current_user():
    user = getattr(g, 'user', None)
    if user is None or not getattr(user, 'is_authenticated', True):
        return None
    return user


def _ok(result=None, message='success'):
    return {'status': 0, 'message': message, 'result': result if result is not None else {}}


def _fail(message, code=400):
    return jsonify({'status': -1, 'message': message, 'result': ''}), code


def _cluster_config(cluster_name=None):
    clusters = conf.get('CLUSTERS', {})
    if cluster_name:
        cluster = clusters.get(cluster_name)
        if not cluster:
            raise ValueError('集群配置不存在：%s' % cluster_name)
        return cluster
    env = conf.get('ENVIRONMENT')
    cluster = clusters.get(env)
    if not cluster:
        raise ValueError('默认集群配置不存在：CLUSTERS[%s]' % env)
    return cluster


def _resolve_source(source_type, source_id):
    """返回 {owner, namespace, cluster, volume_mount, default_logdir, object}。"""
    if source_type not in SOURCE_TYPES:
        raise ValueError('不支持的 source_type：%r（可选 notebook/workflow）' % source_type)
    if source_type == 'notebook':
        notebook = db.session.query(Notebook).filter_by(id=source_id).first()
        if not notebook:
            return None
        owner = notebook.created_by.username if notebook.created_by else ''
        project = notebook.project
        cluster = project.cluster if project else _cluster_config()
        namespace = notebook.namespace or (project.notebook_namespace if project else 'jupyter')
        volume_mount = notebook.volume_mount or (project.volume_mount if project else 'kubeflow-user-workspace(pvc):/mnt')
        return {
            'object': notebook,
            'owner': owner,
            'namespace': namespace,
            'cluster': cluster,
            'volume_mount': volume_mount,
            'default_logdir': '/mnt/%s' % owner if owner else '',
        }
    workflow = db.session.query(Workflow).filter_by(id=source_id).first()
    if not workflow:
        return None
    owner = workflow.username or ''
    cluster = _cluster_config(workflow.cluster or None)
    namespace = workflow.namespace or conf.get('PIPELINE_NAMESPACE', 'pipeline')
    pipeline = workflow.pipeline
    volume_mount = 'kubeflow-user-workspace(pvc):/mnt'
    if pipeline and getattr(pipeline, 'project', None) and pipeline.project.volume_mount:
        volume_mount = pipeline.project.volume_mount
    return {
        'object': workflow,
        'owner': owner,
        'namespace': namespace,
        'cluster': cluster,
        'volume_mount': volume_mount,
        'default_logdir': '',
    }


class Tensorboard_ModelView_Api(MyappFormRestApi):
    route_base = '/tensorboard_modelview/api'
    label_title = _('TensorBoard')
    base_permissions = ['can_list']

    def _authorize(self, source):
        user = _current_user()
        if user is None:
            return None, _fail('未登录', 401)
        if not user.is_admin() and source['owner'] != user.username:
            return None, _fail('仅管理员或资源归属者本人可操作 TensorBoard', 403)
        return user, None

    @expose_api(description='启动 TensorBoard', url='/start/<string:source_type>/<int:source_id>',
                methods=['POST'])
    def start(self, source_type, source_id):
        try:
            source = _resolve_source(source_type, source_id)
        except ValueError as e:
            return _fail(str(e), 400)
        if not source:
            return _fail('%s %s 不存在' % (source_type, source_id), 404)
        user, error = self._authorize(source)
        if error:
            return error
        body = request.get_json(silent=True) or {}
        logdir = body.get('logdir') or source['default_logdir']
        try:
            logdir = tb_util.validate_logdir(logdir, source['owner'])
            name = tb_util.tensorboard_name(source_type, source_id)
            port = int(body.get('port') or tb_util.TB_PORT)
            path_prefix = body.get('path_prefix')
            deployment = tb_util.build_tensorboard_deployment(
                name=name,
                namespace=source['namespace'],
                logdir=logdir,
                username=source['owner'],
                image=body.get('image'),
                port=port,
                volume_mount=source['volume_mount'],
                node_selector=body.get('node_selector') or 'cpu=true',
                resource_cpu=str(body.get('resource_cpu') or '1'),
                resource_memory=str(body.get('resource_memory') or '2G'),
                image_pull_secrets=conf.get('HUBSECRET', []),
                annotations={'project': source['cluster'].get('NAME', '')},
                env=body.get('env'),
                path_prefix=path_prefix,
            )
            service = tb_util.build_tensorboard_service(name, source['namespace'], port=port)
            cluster = source['cluster']
            domain = cluster.get('SERVICE_DOMAIN') or conf.get('SERVICE_DOMAIN', '')
            host = tb_util.tensorboard_host(name, domain)
            virtualservice = tb_util.build_tensorboard_virtualservice(
                name, source['namespace'], host, port=port, path_prefix=path_prefix)
            from myapp.utils.py.py_k8s import K8s
            k8s_client = K8s(cluster.get('KUBECONFIG', ''))
            tb_util.apply_tensorboard(k8s_client, deployment, service, virtualservice)
        except ValueError as e:
            return _fail(str(e), 400)
        host_port = cluster.get('HOST', '')
        ingress_port = None
        if host_port:
            host_port = host_port.split('|')[-1].strip()
            if ':' in host_port:
                ingress_port = host_port.split(':')[-1]
        url = tb_util.tensorboard_url(host, port=ingress_port)
        if path_prefix:
            url = '%s/%s/' % (url.rstrip('/'), path_prefix.strip('/'))
        return _ok({
            'name': name,
            'namespace': source['namespace'],
            'host': host,
            'logdir': logdir,
            'url': url,
            'started_by': user.username,
        })

    @expose_api(description='停止 TensorBoard', url='/stop/<string:source_type>/<int:source_id>',
                methods=['POST'])
    def stop(self, source_type, source_id):
        try:
            source = _resolve_source(source_type, source_id)
        except ValueError as e:
            return _fail(str(e), 400)
        if not source:
            return _fail('%s %s 不存在' % (source_type, source_id), 404)
        _, error = self._authorize(source)
        if error:
            return error
        name = tb_util.tensorboard_name(source_type, source_id)
        from myapp.utils.py.py_k8s import K8s
        k8s_client = K8s(source['cluster'].get('KUBECONFIG', ''))
        result = tb_util.delete_tensorboard(k8s_client, name, source['namespace'])
        return _ok(result)

    @expose_api(description='查询 TensorBoard 状态与访问地址', url='/status/<string:source_type>/<int:source_id>',
                methods=['GET'])
    def status(self, source_type, source_id):
        try:
            source = _resolve_source(source_type, source_id)
        except ValueError as e:
            return _fail(str(e), 400)
        if not source:
            return _fail('%s %s 不存在' % (source_type, source_id), 404)
        _, error = self._authorize(source)
        if error:
            return error
        name = tb_util.tensorboard_name(source_type, source_id)
        from myapp.utils.py.py_k8s import K8s
        k8s_client = K8s(source['cluster'].get('KUBECONFIG', ''))
        result = tb_util.query_tensorboard_status(k8s_client, name, source['namespace'])
        cluster = source['cluster']
        domain = cluster.get('SERVICE_DOMAIN') or conf.get('SERVICE_DOMAIN', '')
        host = tb_util.tensorboard_host(name, domain)
        host_port = cluster.get('HOST', '')
        ingress_port = None
        if host_port:
            host_port = host_port.split('|')[-1].strip()
            if ':' in host_port:
                ingress_port = host_port.split(':')[-1]
        result['host'] = host
        result['url'] = tb_util.tensorboard_url(host, port=ingress_port)
        return _ok(result)


appbuilder.add_api(Tensorboard_ModelView_Api)
