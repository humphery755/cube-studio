"""数据大屏（DOC-27）平台侧适配：Superset 嵌入仪表盘 + 按当前用户行级裁剪（guest token rls）。

开源选型（2027-01-01）：Apache Superset（Apache-2.0）——guest token 嵌入 + 行级安全（RLS）可按用户裁剪行数据；
Grafana（已用于基础设施监控，install/kubernetes/prometheus/grafana）为 AGPL 且 OSS 版无行级安全，不用于数据大屏。
平台侧只做适配（不造图表/布局引擎）：
* build_scope(user)：当前用户的数据可见范围（管理员全量；普通用户=本人 + 已加入项目组）；
* build_rls_rules(scope, widget)：可见范围 -> Superset guest token 的 rls 规则（clause 为 SQL 过滤条件）；
* SupersetClient：POST /api/v1/security/login 换 access token，POST /api/v1/security/guest_token/ 签 guest token；
* layout_payload(user)：/dashboard/api/layout 的 title/subtitle + groups->rows->columns(url)/ratio；
* widget_payload(widget_id, user)：/dashboard/api/widget/<id> 的嵌入配置（domain / embedded uuid / guest_token / ui_config）。

Superset 不可达/配置缺失/HTTP 错误一律显式抛 DashboardBackendError（或透传 requests 异常），不静默降级。
部署与看板初始化见 install/kubernetes/superset/（values.yaml / superset_config.py / bootstrap_dashboard.py）。
"""
import requests

from myapp import app

conf = app.config

# 数据大屏组件目录：每个 widget 对应一张 Superset 嵌入仪表盘（SUPERSET_DASHBOARDS[widget_id] = embedded uuid）。
# dataset 是该组件底层 Superset 数据集的平台表名——决定 build_rls_rules 用哪条行级裁剪子句。
WIDGETS = (
    {
        'widget_id': 'workflow_stats', 'title': '任务统计', 'group': '任务运营',
        'dataset': 'workflow', 'width': 0.5, 'height': 0.32,
        'ui_config': {'hideTitle': False, 'hideTab': True, 'hideChartControls': True,
                      'filters': {'visible': False, 'expanded': False}},
    },
    {
        'widget_id': 'pipeline_stats', 'title': '训练任务流分布', 'group': '任务运营',
        'dataset': 'pipeline', 'width': 0.5, 'height': 0.32,
        'ui_config': {'hideTitle': False, 'hideTab': True, 'hideChartControls': True,
                      'filters': {'visible': False, 'expanded': False}},
    },
    {
        'widget_id': 'etl_stats', 'title': 'ETL 任务流分布', 'group': '任务运营',
        'dataset': 'etl_pipeline', 'width': 1.0, 'height': 0.30,
        'ui_config': {'hideTitle': False, 'hideTab': True, 'hideChartControls': True,
                      'filters': {'visible': False, 'expanded': False}},
    },
    {
        'widget_id': 'dataset_stats', 'title': '数据集统计', 'group': '资产与服务',
        'dataset': 'dataset', 'width': 0.5, 'height': 0.32,
        'ui_config': {'hideTitle': False, 'hideTab': True, 'hideChartControls': True,
                      'filters': {'visible': False, 'expanded': False}},
    },
    {
        'widget_id': 'model_stats', 'title': '训练模型统计', 'group': '资产与服务',
        'dataset': 'model', 'width': 0.5, 'height': 0.32,
        'ui_config': {'hideTitle': False, 'hideTab': True, 'hideChartControls': True,
                      'filters': {'visible': False, 'expanded': False}},
    },
    {
        'widget_id': 'inference_stats', 'title': '推理服务状态', 'group': '资产与服务',
        'dataset': 'inferenceservice', 'width': 0.5, 'height': 0.32,
        'ui_config': {'hideTitle': False, 'hideTab': True, 'hideChartControls': True,
                      'filters': {'visible': False, 'expanded': False}},
    },
    {
        'widget_id': 'sqllab_stats', 'title': 'SQL 查询统计', 'group': '资产与服务',
        'dataset': 'sqlab_query', 'width': 0.5, 'height': 0.32,
        'ui_config': {'hideTitle': False, 'hideTab': True, 'hideChartControls': True,
                      'filters': {'visible': False, 'expanded': False}},
    },
)

PROJECT_SCOPED_DATASETS = ('pipeline', 'etl_pipeline', 'model', 'inferenceservice')
USER_SCOPED_DATASETS = ('workflow', 'sqlab_query')


class DashboardBackendError(RuntimeError):
    """数据大屏后端错误（Superset 不可达/配置缺失/响应异常），调用方直接上抛。"""

    def __init__(self, message, status=None, body=None):
        super(DashboardBackendError, self).__init__(message)
        self.status = status
        self.body = body


def get_widget(widget_id):
    for widget in WIDGETS:
        if widget['widget_id'] == widget_id:
            return widget
    raise DashboardBackendError('数据大屏组件不存在: %s' % widget_id)


def build_scope(user):
    """当前用户的数据大屏可见范围：管理员全量；普通用户=本人用户名 + 已加入项目组 id 列表。"""
    if user is None:
        raise DashboardBackendError('缺少登录用户上下文，无法计算数据大屏可见范围')
    if user.is_admin():
        return {'is_admin': True, 'username': user.username, 'project_ids': None}
    from myapp import db, security_manager
    project_ids = sorted(set(int(pid) for pid in security_manager.get_join_projects_id(db.session)))
    return {'is_admin': False, 'username': user.username, 'project_ids': project_ids}


def _sql_quote(text):
    return str(text or '').replace("'", "''")


def _rls_clause(dataset, scope):
    """按数据集生成行级裁剪 SQL 子句（与平台列表页可见性同口径）。"""
    username = _sql_quote(scope['username'])
    project_ids = scope.get('project_ids') or []
    if dataset in USER_SCOPED_DATASETS:
        return "username = '%s'" % username
    if dataset in PROJECT_SCOPED_DATASETS:
        if not project_ids:
            return '1 = 0'
        return 'project_id IN (%s)' % ','.join(str(int(pid)) for pid in project_ids)
    if dataset == 'dataset':
        return "(owner LIKE '%%%s%%' OR owner LIKE '%%*%%')" % username
    raise DashboardBackendError('数据大屏数据集 %s 没有定义行级裁剪规则，拒绝签发无过滤令牌' % dataset)


def build_rls_rules(scope, widget, dataset_ids=None):
    """可见范围 -> Superset guest token rls 规则列表。

    SUPERSET_DATASET_IDS（dataset 表名 -> Superset 数据集 id）配置了则发出带 dataset 作用域的规则；
    未配置时发全局规则（clause 仅适用该 widget 底层数据集——guest token 只授权该 widget 仪表盘）。
    """
    if scope.get('is_admin'):
        return []
    clause = _rls_clause(widget['dataset'], scope)
    dataset_ids = dataset_ids if dataset_ids is not None else (conf.get('SUPERSET_DATASET_IDS', {}) or {})
    dataset_id = dataset_ids.get(widget['dataset'])
    if dataset_id:
        return [{'dataset': int(dataset_id), 'clause': clause}]
    return [{'clause': clause}]


class SupersetClient:
    """Superset REST 客户端：登录换 access token、按资源签 guest token（HTTP 错误/超时显式抛错）。"""

    def __init__(self, base_url=None, username=None, password=None, timeout=None):
        self.base_url = (base_url if base_url is not None else conf.get('SUPERSET_URL', '')).strip().rstrip('/')
        if not self.base_url:
            raise DashboardBackendError('未配置 SUPERSET_URL，无法获取数据大屏嵌入令牌')
        self.username = username if username is not None else conf.get('SUPERSET_USERNAME', '')
        self.password = password if password is not None else conf.get('SUPERSET_PASSWORD', '')
        self.timeout = float(timeout if timeout is not None else conf.get('SUPERSET_TIMEOUT', 10))

    def _post(self, path, payload, headers=None):
        resp = requests.post(self.base_url + path, json=payload, headers=headers or {}, timeout=self.timeout)
        if resp.status_code != 200:
            raise DashboardBackendError(
                'Superset POST %s 返回 %s' % (path, resp.status_code),
                status=resp.status_code, body=resp.text[:500],
            )
        try:
            data = resp.json()
        except ValueError as e:
            raise DashboardBackendError('Superset POST %s 响应不是合法 JSON（%s）' % (path, e))
        if not isinstance(data, dict):
            raise DashboardBackendError('Superset POST %s 响应格式错误（非对象）' % path)
        return data

    def login(self):
        data = self._post('/api/v1/security/login',
                          {'username': self.username, 'password': self.password, 'provider': 'db', 'refresh': False})
        token = data.get('access_token')
        if not token:
            raise DashboardBackendError('Superset 登录响应缺少 access_token')
        return token

    def guest_token(self, resources, rls, user_info):
        """签 guest token：POST /api/v1/security/guest_token/（body: user/resources/rls）。"""
        access_token = self.login()
        data = self._post(
            '/api/v1/security/guest_token/',
            {'user': user_info, 'resources': resources, 'rls': rls},
            headers={'Authorization': 'Bearer %s' % access_token},
        )
        token = data.get('token')
        if not token:
            raise DashboardBackendError('Superset guest_token 响应缺少 token')
        return token


def _embed_config(widget_id):
    dashboards = conf.get('SUPERSET_DASHBOARDS', {}) or {}
    embedded = dashboards.get(widget_id)
    if not embedded:
        raise DashboardBackendError(
            '数据大屏组件 %s 未配置 Superset 嵌入仪表盘 uuid（config SUPERSET_DASHBOARDS）' % widget_id)
    return embedded


def layout_payload(user):
    """GET /dashboard/api/layout 的 result：title/subtitle + groups -> rows -> columns(url, ratio)。

    布局只做分组与行内按宽度装箱（每列一个 widget）；图表本身由 Superset 渲染，前端 iframe 承载。
    """
    scope = build_scope(user)
    groups = {}
    for widget in WIDGETS:
        groups.setdefault(widget['group'], []).append(widget)
    result_groups = []
    for group_name, widgets in groups.items():
        rows = []
        current = None
        used_width = 0.0
        for widget in widgets:
            if current is None or used_width + widget['width'] > 1.0001:
                current = {'columns': []}
                rows.append(current)
                used_width = 0.0
            current['columns'].append({
                'widget_id': widget['widget_id'],
                'title': widget['title'],
                'url': '/dashboard/api/widget/%s' % widget['widget_id'],
                'ratio': {'width': widget['width'], 'height': widget['height']},
            })
            used_width += widget['width']
        for row in rows:
            row['height'] = max(col['ratio']['height'] for col in row['columns']) if row['columns'] else 0
        result_groups.append({'name': group_name, 'rows': rows})
    return {
        'title': conf.get('DASHBOARD_TITLE', '数据大屏'),
        'subtitle': conf.get('DASHBOARD_SUBTITLE', '平台运营看板'),
        'scope': {
            'is_admin': scope['is_admin'],
            'username': scope['username'],
            'project_count': None if scope['is_admin'] else len(scope['project_ids'] or []),
        },
        'groups': result_groups,
    }


def widget_payload(widget_id, user):
    """GET /dashboard/api/widget/<id> 的 result：Superset 嵌入配置（前端用 embedded-sdk 挂 iframe）。"""
    widget = get_widget(widget_id)
    scope = build_scope(user)
    embedded_uuid = _embed_config(widget_id)
    client = SupersetClient()
    rls_rules = build_rls_rules(scope, widget)
    guest_token = client.guest_token(
        resources=[{'type': 'dashboard', 'id': embedded_uuid}],
        rls=rls_rules,
        user_info={'username': scope['username'], 'first_name': scope['username'], 'last_name': ''},
    )
    return {
        'widget_id': widget_id,
        'title': widget['title'],
        'type': 'superset',
        'superset_domain': client.base_url,
        'dashboard_uuid': embedded_uuid,
        'guest_token': guest_token,
        'ui_config': widget.get('ui_config') or {},
        'rls_count': len(rls_rules),
    }
