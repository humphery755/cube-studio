"""存储租赁视图：/storage_lease_modelview/api（列表/创建 + 专用扩容/释放端点），非 admin 仅本人。"""
from flask import g, request
from flask_appbuilder import expose
from flask_appbuilder.baseviews import expose_api
from flask_babel import lazy_gettext as _

from myapp import appbuilder, conf, db
from myapp.exceptions import MyappException
from myapp.models.model_storage_lease import StorageLease
from myapp.utils.rental import storage

from .base import MyappFilter
from .baseApi import MyappModelRestApi
from .baseSQLA import MyappSQLAInterface as SQLAInterface

STORAGE_DISABLED_MSG = '存储租赁功能未开启（ENABLE_RENTAL=False）'


class StorageLeaseOwnerFilter(MyappFilter):
    """存储盘可见性：非 admin 只能看到自己的 workspace/共享盘，admin 全量。"""

    def apply(self, query, func):
        user = getattr(g, 'user', None)
        if user is not None and user.is_admin():
            return query
        if user is None:
            return query.filter(StorageLease.id == -1)
        return query.filter(StorageLease.user_id == user.id)


def _current_user():
    user = getattr(g, 'user', None)
    if user is None or not getattr(user, 'is_authenticated', True):
        return None
    return user


def _owned(lease, user):
    if user is None:
        raise MyappException('未登录')
    if user.is_admin():
        return True
    if lease.user_id != user.id:
        raise MyappException('无权操作他人存储盘')
    return True


def _ok(result=None, message='success'):
    return {'status': 0, 'message': message, 'result': result if result is not None else {}}


def _lease_dict(lease):
    return {
        'id': lease.id,
        'name': lease.name,
        'user_id': lease.user_id,
        'cluster': lease.cluster,
        'is_workspace': lease.is_workspace,
        'size': lease.size,
        'mount_path': lease.mount_path,
        'pvc_name': lease.pvc_name,
        'status': lease.status,
        'expand': lease.expand,
        'chargeable_gb': storage.chargeable_gb(lease),
        'created_on': lease.created_on.strftime('%Y-%m-%d %H:%M:%S') if lease.created_on else '',
    }


class StorageLease_ModelView(MyappModelRestApi):
    route_base = '/storage_lease_modelview/api'
    label_title = _('存储租赁')
    datamodel = SQLAInterface(StorageLease)

    # 扩容/释放走专用端点，不在普通编辑表单里（无 can_edit / can_delete）
    base_permissions = ['can_list', 'can_show', 'can_add']
    base_filters = [['id', StorageLeaseOwnerFilter, lambda: []]]
    base_order = ('id', 'desc')
    order_columns = ['id']
    list_columns = ['name', 'user_id', 'cluster', 'is_workspace', 'size', 'mount_path', 'pvc_name', 'status']
    show_columns = list_columns + ['expand', 'created_on']
    add_columns = ['name', 'cluster', 'is_workspace', 'size']
    search_columns = ['name', 'cluster']
    label_columns = {
        'name': _('名称'),
        'user_id': _('用户id'),
        'cluster': _('集群'),
        'is_workspace': _('用户 workspace'),
        'size': _('容量（GB）'),
        'mount_path': _('挂载点'),
        'pvc_name': _('PVC 名称'),
        'status': _('状态'),
        'expand': _('扩展参数'),
    }

    @expose('/', methods=['GET'])
    def get_list(self, **kwargs):
        if not conf.get('ENABLE_RENTAL', False):
            return self.response_error(403, message=STORAGE_DISABLED_MSG)
        return super().get_list(**kwargs)

    def pre_add(self, item):
        storage.require_enabled()
        user = _current_user()
        if user is None:
            raise MyappException('未登录')
        storage.prepare_new_lease(item, user, db.session)

    def post_add(self, item):
        storage.finalize_new_lease(db.session, item)

    def _get_lease(self, lease_id):
        lease = db.session.query(StorageLease).get(lease_id)
        if not lease:
            raise MyappException('存储盘 %s 不存在' % lease_id)
        _owned(lease, _current_user())
        return lease

    @expose_api(description='用户 workspace 惰性自动创建（每用户+集群唯一）', url='/workspace', methods=['POST'])
    def workspace(self):
        if not conf.get('ENABLE_RENTAL', False):
            return self.response_error(403, message=STORAGE_DISABLED_MSG)
        try:
            user = _current_user()
            if user is None:
                raise MyappException('未登录')
            data = request.get_json(silent=True) or {}
            cluster = data.get('cluster') or conf.get('ENVIRONMENT') or ''
            lease = storage.ensure_workspace(db.session, user, cluster)
            return _ok(_lease_dict(lease))
        except MyappException as e:
            return self.response_error(400, message=str(e))

    @expose_api(description='扩容：仅可扩容，有 StorageClass 时在线 resize PVC', url='/resize/<int:lease_id>', methods=['POST'])
    def resize(self, lease_id):
        if not conf.get('ENABLE_RENTAL', False):
            return self.response_error(403, message=STORAGE_DISABLED_MSG)
        try:
            lease = self._get_lease(lease_id)
            data = request.get_json(silent=True) or {}
            if data.get('size') in (None, ''):
                raise MyappException('缺少新容量 size')
            try:
                new_size = float(data.get('size'))
            except (TypeError, ValueError):
                raise MyappException('容量必须为数字：%s' % data.get('size'))
            bill = storage.resize_lease(db.session, lease, new_size)
            return _ok({'lease': _lease_dict(lease), 'bill_id': bill.bill_id if bill else ''})
        except MyappException as e:
            return self.response_error(400, message=str(e))

    @expose_api(description='释放：结算最后一段并删除 PVC（删数据逃生口）', url='/release/<int:lease_id>', methods=['POST'])
    def release(self, lease_id):
        if not conf.get('ENABLE_RENTAL', False):
            return self.response_error(403, message=STORAGE_DISABLED_MSG)
        try:
            lease = self._get_lease(lease_id)
            bill = storage.release_lease(db.session, lease)
            return _ok({'lease': _lease_dict(lease), 'bill_id': bill.bill_id if bill else ''})
        except MyappException as e:
            return self.response_error(400, message=str(e))


appbuilder.add_api(StorageLease_ModelView)
