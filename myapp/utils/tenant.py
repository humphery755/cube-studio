"""多租户隔离（L29-4）：租户 = MyUser.org；开关 ENABLE_MULTI_TENANT（默认关）。

可见范围（官方文档「多租户隔离」）：
- 系统管理员（username=='admin' 或 org=='system' 或 org 为空）：全部租户；
- 租户管理员（本租户内 admin 角色）：本租户（同 org）的数据；
- 普通用户：自己的数据（既有 *_Filter 负责），叠加同 org 约束。

与资源组 org（Project.expand.org / Task.org / Notebook.org 的调度标签）同名不同义：
租户只读 MyUser.org，不改变调度语义。
"""
from sqlalchemy import or_

# 租户隔离覆盖的业务表（官方文档列出的范围）。未列出的表（算子模板、镜像仓库、仓库等平台公共数据）不做隔离。
TENANT_SCOPED_TABLES = {
    'project', 'notebook', 'task', 'pipeline', 'workflow', 'inferenceservice', 'service',
    'model', 'dataset', 'dimension', 'metadata_table', 'metadata_metric', 'docker', 'images',
    'storage', 'message', 'sqlab_query', 'etl_pipeline', 'etl_task', 'nni', 'service_pipeline',
    'chat', 'approval', 'quota', 'ab_user',
}

# 归属用户列不是 created_by_fk 的表
TENANT_OWNER_COLUMNS = {
    'bill': 'user_id',
    'pod': 'user_id',
    'chat_log': 'user_id',
    'ab_user': 'id',
}


def multi_tenant_enabled():
    from myapp import conf
    return bool(conf.get('ENABLE_MULTI_TENANT', False))


def is_system_user(user):
    """系统管理员：跨租户可见。"""
    if not user:
        return True
    return user.username == 'admin' or user.org == 'system' or not user.org


def tenant_user_ids(org):
    from myapp import db
    from myapp.security import MyUser
    return [row[0] for row in db.session.query(MyUser.id).filter(MyUser.org == org).all()]


def apply_tenant_filter(query, model):
    """按当前登录用户的租户收窄查询。

    开关关、系统管理员、模型不在隔离范围：原样返回。
    其余：只保留归属用户为同 org 的行，以及无归属用户的行（平台种子/系统创建，对所有租户可见）。
    """
    if not multi_tenant_enabled():
        return query

    from flask import g
    user = getattr(g, 'user', None)
    if user is None or not getattr(user, 'id', None) or is_system_user(user):
        return query

    table = getattr(model, '__tablename__', '')
    if table not in TENANT_SCOPED_TABLES:
        return query

    column = getattr(model, TENANT_OWNER_COLUMNS.get(table, 'created_by_fk'), None)
    if column is None:
        return query

    return query.filter(or_(column.is_(None), column.in_(tenant_user_ids(user.org))))


def node_in_tenant(labels, user):
    """机器按租户隔离：节点的 org 标签等于用户租户时可见（系统管理员不限）。"""
    if not multi_tenant_enabled() or is_system_user(user):
        return True
    return (labels or {}).get('org') == user.org


def username_in_tenant(username, user):
    """按用户名判断资源行是否属于当前租户（用于 k8s pod 等无 created_by_fk 的资源统计）。"""
    if not multi_tenant_enabled() or is_system_user(user):
        return True
    from myapp import db
    from myapp.security import MyUser
    owner = db.session.query(MyUser).filter(MyUser.username == username).first()
    if owner is None:
        return True
    return owner.org == user.org


def filter_rows(rows, user, key='username'):
    """按租户过滤 k8s 资源统计行（一次查询取本租户用户名集合）；开关关/系统管理员原样返回。"""
    if not multi_tenant_enabled() or is_system_user(user):
        return rows
    from myapp import db
    from myapp.security import MyUser
    names = {row[0] for row in db.session.query(MyUser.username).filter(MyUser.org == user.org).all()}
    return [row for row in rows if row.get(key) in names or not row.get(key)]
