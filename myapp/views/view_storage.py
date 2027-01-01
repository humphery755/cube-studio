import json
import logging
import re

from flask import g, request
from flask_appbuilder import action
from flask_babel import lazy_gettext as _
from wtforms import SelectField

from myapp import app, appbuilder, db
from myapp.forms import MySelect2Widget
from myapp.models.model_storage import Storage
from myapp.models.model_team import Project

from .baseApi import MyappModelRestApi
from .baseSQLA import MyappSQLAInterface as SQLAInterface

conf = app.config
logger = logging.getLogger(__name__)

# 存储盘类型：pvc/nfs 为平台直连；cfs/oss/cos/nas/glusterfs/cephfs/s3 走集群 CSI StorageClass 动态制备（L38-2，用户 2027-01-01 改判）
STORAGE_TYPE_CHOICES = [
    ('pvc', 'pvc'),
    ('nfs', 'nfs'),
    ('cfs', 'cfs'),
    ('oss', 'oss'),
    ('cos', 'cos'),
    ('nas', 'nas'),
    ('glusterfs', 'glusterfs'),
    ('cephfs', 'cephfs'),
    ('s3', 's3'),
]


def storage_volume_entry(storage):
    """Storage 行 → project.expand.volume_mount 的卷条目（既有挂载链语法）。

    pvc → `{name}(pvc-share):{mount_path}`（整盘共享，项目组多成员共用）
    nfs → `{server}{path}(nfs):{mount_path}`（job-template 客户端 (nfs) 卷语法）
    csi 类型 → `{name}(storage):{mount_path}`（PVC claimName=存储盘名，卷由 StorageClass+CSI 制备）
    """
    mount_path = (storage.mount_path or '').strip() or '/mnt/%s' % storage.name
    if storage.type == 'nfs':
        server = (storage.server or '').strip()
        path = (storage.path or '').strip()
        if not server or not path:
            raise ValueError('NFS 存储盘必须填写 server 与 path')
        return '%s%s(nfs):%s' % (server, path, mount_path)
    if storage.type != 'pvc':
        return '%s(storage):%s' % (storage.name, mount_path)
    return '%s(pvc-share):%s' % (storage.name, mount_path)


def _bind_project(project, storage):
    """把存储盘卷条目追加进项目组 expand.volume_mount（不影响既有挂载链）。"""
    if storage.type not in ('pvc', 'nfs'):
        from myapp.utils.storage_provisioner import ensure_pvc
        ensure_pvc(storage)
    expand = json.loads(project.expand) if project.expand else {}
    volume_mount = expand.get('volume_mount', '') or ''
    entry = storage_volume_entry(storage)
    existing = [v.strip() for v in re.split(',|;|\n|\t', volume_mount) if v.strip()]
    if entry not in existing:
        existing.append(entry)
    expand['volume_mount'] = ','.join(existing).strip(',')
    project.expand = json.dumps(expand, ensure_ascii=False)


# 存储盘管理 API：CRUD + 绑定项目组（写 project.expand.volume_mount）
class Storage_ModelView(MyappModelRestApi):
    route_base = '/storage_modelview/api'
    label_title = _('存储资源')
    datamodel = SQLAInterface(Storage)

    base_permissions = ['can_add', 'can_show', 'can_edit', 'can_list', 'can_delete']
    base_order = ("id", "desc")
    order_columns = ['id']
    list_columns = ['name', 'type', 'capacity', 'full_path', 'mount_path']
    add_columns = ['name', 'describe', 'type', 'capacity', 'server', 'path', 'mount_path', 'expand']
    edit_columns = add_columns
    show_columns = ['id', 'name', 'describe', 'type', 'capacity', 'server', 'path', 'mount_path', 'expand']

    label_columns = {
        "name": _("名称"),
        "describe": _("描述"),
        "type": _("类型"),
        "capacity": _("容量"),
        "server": _("server地址"),
        "path": _("导出路径"),
        "mount_path": _("容器内挂载点"),
        "full_path": _("卷源"),
        "actions": _("操作"),
    }

    def __init__(self, **kargs):
        super().__init__(**kargs)
        self.add_form_extra_fields['type'] = SelectField(
            _('类型'),
            description=_('pvc/nfs 平台直连；cfs/oss/cos/nas/glusterfs/cephfs/s3 走 CSI StorageClass（扩展参数填 storage_class 与 access_mode）'),
            widget=MySelect2Widget(new_web=False, can_input=False),
            choices=STORAGE_TYPE_CHOICES,
            default='pvc',
        )

    @action("bind_project", "绑定项目组", "把该存储盘追加到所选项目组的挂载列表（既有无损）", "fa-link", single=False)
    def bind_project(self, items):
        if not g.user.is_admin():
            return {"ok": False, "message": "仅管理员可绑定项目组"}
        # 多选 storage 行，对每个 storage 绑定请求体里指定的项目组
        json_result = []
        for storage in items:
            result = self._bind_one(storage)
            json_result.append(result)
        return json.dumps(json_result, ensure_ascii=False, indent=4)

    def _bind_one(self, storage):
        data = request.get_json(silent=True) or {}
        project_names = data.get('projects', [])
        if not project_names:
            return {"ok": False, "message": "请选择要绑定的项目组", "storage": storage.name}
        bound = []
        missing = []
        for name in project_names:
            project = db.session.query(Project).filter_by(name=name).first()
            if not project:
                missing.append(name)
                continue
            try:
                _bind_project(project, storage)
                bound.append(name)
            except ValueError as e:
                return {"ok": False, "message": str(e), "storage": storage.name}
        if missing:
            return {"ok": False, "message": "项目组不存在: %s" % ",".join(missing), "storage": storage.name}
        db.session.commit()
        return {"ok": True, "message": "已绑定项目组: %s" % ",".join(bound), "storage": storage.name}


appbuilder.add_api(Storage_ModelView)