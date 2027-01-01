"""Notebook 环境镜像保存 mixin（L48-12）：`/saved_image/<int:pk>`。

接线方式（集成者）：把 `NotebookImageMixin` 加入 `Notebook_ModelView_Api` 继承链
（放在 `Notebook_ModelView_Base` 之前），并把 `model_notebook.py` 的 `save` 属性占位
`<span style="color:red;">环境保存(商业版)</span>` 改为指向 `/notebook_modelview/api/saved_image/<id>` 的链接。
提交完成后由既有 celery 任务 `task.check_notebook_commit` 回写 notebook.images。
"""
from flask import g, jsonify, request
from flask_appbuilder.baseviews import expose_api

from myapp import db, event_logger
from myapp.models.model_job import Repository
from myapp.models.model_notebook import Notebook
from myapp.utils.notebook_image import save_notebook_image


def _current_user():
    user = getattr(g, 'user', None)
    if user is None:
        return None
    if hasattr(user, 'is_authenticated') and not user.is_authenticated:
        return None
    return user


class NotebookImageMixin(object):

    @event_logger.log_this
    @expose_api(description="保存 notebook 环境为镜像（docker commit + push）",
                url='/saved_image/<int:pk>', methods=['GET', 'POST'])
    def saved_image(self, pk):
        user = _current_user()
        if user is None:
            return jsonify({"result": "", "status": -1, "message": "未登录"}), 401
        notebook = db.session.query(Notebook).filter_by(id=pk).first()
        if not notebook:
            return jsonify({"result": "", "status": -1, "message": "notebook 不存在 id=%s" % pk}), 404
        is_admin = bool(getattr(user, 'is_admin', lambda: False)())
        owner_username = notebook.created_by.username if notebook.created_by else ''
        if not is_admin and owner_username != getattr(user, 'username', ''):
            return jsonify({"result": "", "status": -1, "message": "仅管理员或 notebook 归属本人可保存镜像"}), 403
        body = request.get_json(silent=True) or {}
        target_image = body.get('target_image') or request.args.get('target_image')
        repositories = db.session.query(Repository).all()
        from myapp.utils.py.py_k8s import K8s
        try:
            k8s_client = K8s(notebook.project.cluster.get('KUBECONFIG', ''))
            info = save_notebook_image(notebook, k8s_client, repositories=repositories,
                                       target_image=target_image, username=user.username)
        except ValueError as e:
            return jsonify({"result": "", "status": -1, "message": str(e)}), 400
        from myapp.tasks.async_task import check_notebook_commit
        check_notebook_commit.apply_async(kwargs={
            "notebook_id": notebook.id,
            "target_image": info['target_image'],
        })
        result = {
            'notebook_id': notebook.id,
            'name': notebook.name,
            'pod_name': info['pod_name'],
            'namespace': info['namespace'],
            'target_image': info['target_image'],
            'container_id': info['container_id'],
            'node_name': info['node_name'],
        }
        return jsonify({"result": result, "status": 0, "message": "success"})
