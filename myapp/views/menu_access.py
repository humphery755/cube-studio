"""RBAC 菜单可见性（G1-5 / L29-2）：ENABLE_RBAC 开时非 admin 的菜单按 role→permission 矩阵过滤。

菜单项的 menu_type=="api" 叶子按 url 的 route_base 映射到 FAB 视图的 class_permission_name，
校验 can_list；未授权的叶子移除，子项全被移除的分组一并移除。
前端路由（innerRoute）/外链/iframe 等无对应 FAB 视图的菜单项不参与过滤（仍受原有 admin 门禁约束）。
开关关闭或 admin 用户：原样返回。
"""
from flask import g

from myapp import appbuilder, conf


def _is_admin():
    user = getattr(g, 'user', None)
    return bool(user is not None and getattr(user, 'is_authenticated', False) and user.is_admin())


def view_name_for_url(url):
    path = str(url or '').split('?')[0].rstrip('/')
    if not path.startswith('/'):
        return None
    for view in getattr(appbuilder, 'baseviews', []) or []:
        if (getattr(view, 'route_base', '') or '').rstrip('/') == path:
            return getattr(view, 'class_permission_name', view.__class__.__name__)
    return None


def filter_menu_by_rbac(menu, allowed):
    result = []
    for item in menu or []:
        item = dict(item)
        children = item.get('children')
        if children:
            item['children'] = filter_menu_by_rbac(children, allowed)
            if not item['children']:
                continue
        elif item.get('menu_type') == 'api':
            view_name = view_name_for_url(item.get('url'))
            if view_name and not allowed('can_list', view_name):
                continue
        result.append(item)
    return result


def apply_rbac_visibility(menu):
    if not conf.get('ENABLE_RBAC', False) or _is_admin():
        return menu
    return filter_menu_by_rbac(menu, appbuilder.sm.has_access)
