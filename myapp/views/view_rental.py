"""算力租赁视图：/rental_instance_modelview/api（CRUD + 市场 + 开机/关机/释放 + SSH），非 admin 仅本人。"""
from flask import g, request
from flask_appbuilder import expose
from flask_appbuilder.baseviews import expose_api
from flask_babel import lazy_gettext as _

from myapp import appbuilder, conf, db
from myapp.exceptions import MyappException
from myapp.models.model_rental_instance import RentalInstance
from myapp.utils.rental import instance as rental_instance
from myapp.utils.rental import market as rental_market

from .base import MyappFilter
from .baseApi import MyappModelRestApi
from .baseSQLA import MyappSQLAInterface as SQLAInterface

RENTAL_DISABLED_MSG = '算力租赁功能未开启（ENABLE_RENTAL=False）'

_INSTANCE_FIELDS = (
    'id', 'rental_type', 'charge_mode', 'price_per_hour', 'price_text', 'auto_renew',
    'image_category', 'image_config', 'resource_cpu', 'resource_memory', 'resource_gpu',
    'status', 'pod_name', 'namespace', 'host', 'url', 'ssh_host', 'ssh_port', 'ssh_user',
    'storage_lease_id', 'start_time', 'stop_time', 'release_time', 'expand', 'created_on',
)


class RentalOwnerFilter(MyappFilter):
    """租赁实例可见性：非 admin 只能看到自己创建的实例，admin 全量。"""

    def apply(self, query, func):
        user = getattr(g, 'user', None)
        if user is not None and user.is_admin():
            return query
        if user is None:
            return query.filter(RentalInstance.id == -1)
        return query.filter(RentalInstance.created_by_fk == user.id)


def _current_user():
    user = getattr(g, 'user', None)
    if user is None or not getattr(user, 'is_authenticated', True):
        return None
    return user


def _owned(instance, user):
    if user is None:
        raise MyappException('未登录')
    if user.is_admin():
        return True
    if instance.created_by_fk != user.id:
        raise MyappException('无权操作他人租赁实例')
    return True


def _ok(result=None, message='success'):
    return {'status': 0, 'message': message, 'result': result if result is not None else {}}


def _instance_dict(instance):
    data = {field: getattr(instance, field) for field in _INSTANCE_FIELDS}
    data['created_on'] = instance.created_on.strftime('%Y-%m-%d %H:%M:%S') if instance.created_on else ''
    return data


class Rental_ModelView(MyappModelRestApi):
    route_base = '/rental_instance_modelview/api'
    label_title = _('算力租赁')
    datamodel = SQLAInterface(RentalInstance)

    base_permissions = ['can_add', 'can_show', 'can_edit', 'can_list', 'can_delete']
    base_filters = [['id', RentalOwnerFilter, lambda: []]]
    base_order = ('id', 'desc')
    order_columns = ['id']
    list_columns = ['rental_type', 'charge_mode', 'price_per_hour', 'auto_renew', 'image_category',
                    'resource_cpu', 'resource_memory', 'resource_gpu', 'status', 'pod_name', 'url', 'start_time']
    show_columns = ['id', 'rental_type', 'charge_mode', 'price_per_hour', 'price_text', 'auto_renew',
                    'image_category', 'image_config', 'resource_cpu', 'resource_memory', 'resource_gpu',
                    'status', 'pod_name', 'namespace', 'host', 'url', 'ssh_host', 'ssh_port', 'ssh_user',
                    'storage_lease_id', 'start_time', 'stop_time', 'release_time', 'expand', 'created_on']
    add_columns = ['rental_type', 'charge_mode', 'auto_renew', 'image_category', 'image_config',
                   'resource_cpu', 'resource_memory', 'resource_gpu', 'storage_lease_id']
    edit_columns = ['auto_renew', 'price_text', 'storage_lease_id']
    search_columns = ['rental_type', 'charge_mode', 'image_category', 'status']
    label_columns = {
        'rental_type': _('租赁类型'),
        'charge_mode': _('计费方式'),
        'price_per_hour': _('每小时单价'),
        'price_text': _('价格描述'),
        'auto_renew': _('自动续费'),
        'image_category': _('镜像类目'),
        'image_config': _('镜像配置'),
        'resource_cpu': _('CPU'),
        'resource_memory': _('内存'),
        'resource_gpu': _('GPU'),
        'status': _('状态'),
        'pod_name': _('Pod'),
        'namespace': _('命名空间'),
        'host': _('入口域名'),
        'url': _('访问地址'),
        'ssh_host': _('SSH 主机'),
        'ssh_port': _('SSH 端口'),
        'ssh_user': _('SSH 用户'),
        'storage_lease_id': _('绑定共享盘'),
        'start_time': _('最近开机时间'),
        'stop_time': _('最近关机时间'),
        'release_time': _('释放时间'),
    }

    @expose('/', methods=['GET'])
    def get_list(self, **kwargs):
        if not conf.get('ENABLE_RENTAL', False):
            return self.response_error(403, message=RENTAL_DISABLED_MSG)
        return super().get_list(**kwargs)

    def pre_add(self, item):
        rental_instance.require_enabled()
        user = _current_user()
        if user is None:
            raise MyappException('未登录')
        rental_instance.apply_instance_defaults(item, user)

    def post_add(self, item):
        rental_instance.assign_ssh_port(item)
        db.session.commit()

    def pre_update(self, item):
        rental_instance.require_enabled()
        _owned(item, _current_user())

    def pre_delete(self, item):
        rental_instance.require_enabled()
        _owned(item, _current_user())
        if item.status != rental_instance.STATUS_RELEASED:
            raise MyappException('租赁实例需先释放再删除')

    def _get_instance(self, rental_id):
        item = db.session.query(RentalInstance).get(rental_id)
        if not item:
            raise MyappException('租赁实例 %s 不存在' % rental_id)
        _owned(item, _current_user())
        return item

    @expose_api(description='算力市场：各集群节点空闲资源与 RENTAL_PRICES 单价', url='/market', methods=['GET'])
    def market(self):
        if not conf.get('ENABLE_RENTAL', False):
            return self.response_error(403, message=RENTAL_DISABLED_MSG)
        try:
            result = rental_market.market_overview()
        except MyappException as e:
            return self.response_error(400, message=str(e))
        return _ok(result)

    @expose_api(description='开机：拉起独立 Pod 与泛域名入口', url='/start/<int:rental_id>', methods=['POST'])
    def start(self, rental_id):
        if not conf.get('ENABLE_RENTAL', False):
            return self.response_error(403, message=RENTAL_DISABLED_MSG)
        try:
            item = self._get_instance(rental_id)
            rental_instance.start_instance(item)
            return _ok(_instance_dict(item))
        except MyappException as e:
            return self.response_error(400, message=str(e))

    @expose_api(description='关机：删除 Pod/Service/入口并累计使用时长', url='/stop/<int:rental_id>', methods=['POST'])
    def stop(self, rental_id):
        if not conf.get('ENABLE_RENTAL', False):
            return self.response_error(403, message=RENTAL_DISABLED_MSG)
        try:
            item = self._get_instance(rental_id)
            rental_instance.stop_instance(item)
            return _ok(_instance_dict(item))
        except MyappException as e:
            return self.response_error(400, message=str(e))

    @expose_api(description='释放：清理资源并结算费用', url='/release/<int:rental_id>', methods=['POST'])
    def release(self, rental_id):
        if not conf.get('ENABLE_RENTAL', False):
            return self.response_error(403, message=RENTAL_DISABLED_MSG)
        try:
            item = self._get_instance(rental_id)
            rental_instance.release_instance(item)
            return _ok(_instance_dict(item))
        except MyappException as e:
            return self.response_error(400, message=str(e))

    @expose_api(description='SSH 登录信息（仅运行中实例）', url='/ssh/<int:rental_id>', methods=['GET'])
    def ssh(self, rental_id):
        if not conf.get('ENABLE_RENTAL', False):
            return self.response_error(403, message=RENTAL_DISABLED_MSG)
        try:
            item = self._get_instance(rental_id)
            return _ok(rental_instance.get_ssh_info(item))
        except MyappException as e:
            return self.response_error(400, message=str(e))


appbuilder.add_api(Rental_ModelView)
