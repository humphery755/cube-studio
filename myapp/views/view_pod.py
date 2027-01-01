"""计量计费（L36-2 / L36-6）：/pod_modelview/api 是 OpenCost allocation 行的只读适配。

计量与单价由 OpenCost 承担（custom pricing ConfigMap 见 install/kubernetes/opencost/）；
本视图只查询 OpenCost /allocation 并按用户裁剪可见范围（非 admin 仅本人，admin 全量），
不再自研 pod 采集与计价。
"""
from flask import g, request
from flask_appbuilder.baseviews import expose
from flask_babel import lazy_gettext as _

from myapp import appbuilder
from myapp.exceptions import MyappException
from myapp.utils.billing import metering

from .baseFormApi import MyappFormRestApi

LIST_COLUMNS = ['pod', 'cluster', 'namespace', 'pod_type', 'user', 'project',
                'cpu_core_hours', 'ram_gb_hours', 'gpu_hours', 'total_cost',
                'window_start', 'window_end']


def filter_rows_for_user(rows, user):
    """非 admin 仅返回本人 pod 行（按 allocation 归属标签 user）。"""
    if user is not None and user.is_admin():
        return list(rows)
    username = getattr(user, 'username', '') if user is not None else ''
    return [row for row in rows if row.get('user') == username]


def paginate_rows(rows, order_column, order_direction, page_index, page_size):
    if order_column:
        rows = sorted(rows, key=lambda row: (row.get(order_column) is None, row.get(order_column)))
        if order_direction == 'desc':
            rows = list(reversed(rows))
    page_index = max(int(page_index or 0), 0)
    page_size = max(int(page_size or 20), 1)
    start = page_index * page_size
    return rows[start:start + page_size]


class Pod_ModelView(MyappFormRestApi):
    route_base = '/pod_modelview/api'
    label_title = _('计量计费')
    primary_key = 'pod'
    page_size = 50
    list_columns = LIST_COLUMNS
    show_columns = LIST_COLUMNS
    label_columns = {
        'pod': _('容器'),
        'cluster': _('集群'),
        'namespace': _('命名空间'),
        'pod_type': _('pod类型'),
        'user': _('用户'),
        'project': _('项目组'),
        'cpu_core_hours': _('CPU 核小时'),
        'ram_gb_hours': _('内存 GB 小时'),
        'gpu_hours': _('GPU 卡小时'),
        'total_cost': _('费用(元)'),
        'window_start': _('统计开始'),
        'window_end': _('统计结束'),
    }
    description_columns = {
        'total_cost': _('OpenCost 成本分摊结果（自定义单价见 OpenCost custom pricing ConfigMap）'),
    }
    base_permissions = ['can_list', 'can_show']

    def query_list(self, order_column, order_direction, page_index, page_size, filters=None, **kwargs):
        window = request.args.get('window', '') or 'today'
        rows = filter_rows_for_user(metering.pod_rows(window), getattr(g, 'user', None))
        ordered = paginate_rows(rows, order_column, order_direction, page_index, page_size)
        data = [{col: row.get(col, '') for col in LIST_COLUMNS} for row in ordered]
        return len(rows), data

    @expose("/", methods=["GET"])
    def api_list(self, **kwargs):
        try:
            return super().api_list(**kwargs)
        except MyappException as e:
            return self.response(400, status=1, message=str(e), result={})


appbuilder.add_api(Pod_ModelView)
