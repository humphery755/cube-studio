"""成员可用资源组（Project_User.org）消费点：任务/Notebook 创建时的资源组过滤与调度合并。

规则：
- 项目组 expand.org = 项目组绑定的资源组（调度拼 org In (...)）；
- Project_User.org = 成员在该项目组可用的资源组（空=不限制，沿用项目组全集）；admin 不受限；
- 任务/Notebook 的 org 字段（空=沿用成员可用集）必须落在成员可用资源组内，调度时与项目组约束取交集。
"""
import json
import re

from myapp import db
from myapp.exceptions import MyappException


def split_orgs(value):
    if isinstance(value, (list, tuple, set)):
        raw = [str(x) for x in value]
    elif isinstance(value, str):
        raw = re.split('[，,]+', value)
    else:
        return []
    result = []
    for item in raw:
        item = item.strip()
        if item and item not in result:
            result.append(item)
    return result


def _is_admin(user):
    return bool(callable(getattr(user, 'is_admin', None)) and user.is_admin())


def project_orgs(project):
    expand = project.expand or '{}'
    try:
        data = json.loads(expand) if isinstance(expand, str) else expand
    except ValueError:
        data = {}
    orgs = split_orgs(data.get('org')) if isinstance(data, dict) else []
    return orgs or ['public']


def _member_orgs(project_id, user_id):
    from myapp.models.model_team import Project_User
    member = db.session.query(Project_User).filter_by(project_id=project_id, user_id=user_id).first()
    return split_orgs(member.org) if member else []


def allowed_orgs(project, user):
    orgs = project_orgs(project)
    if _is_admin(user):
        return orgs
    member_orgs = _member_orgs(project.id, user.id)
    if not member_orgs:
        return orgs
    return [org for org in orgs if org in member_orgs]


def available_orgs(user):
    """当前用户可选的资源组全集（跨项目组取并集，表单下拉用）。"""
    from myapp.models.model_team import Project, Project_User
    projects = db.session.query(Project).filter_by(type='org').all()
    if _is_admin(user):
        member_orgs = {}
    else:
        member_orgs = {row.project_id: split_orgs(row.org)
                       for row in db.session.query(Project_User).filter_by(user_id=user.id).all()}
    result = []
    for project in projects:
        orgs = project_orgs(project)
        restricted = member_orgs.get(project.id)
        if restricted:
            orgs = [org for org in orgs if org in restricted]
        for org in orgs:
            if org not in result:
                result.append(org)
    return result


def resolve_task_org(project, user, requested_org):
    allowed = allowed_orgs(project, user)
    requested = split_orgs(requested_org)
    if not allowed:
        raise MyappException('当前用户在该项目组没有可用资源组，请联系管理员检查成员资源组（Project_User.org）与项目组资源组配置')
    if not requested:
        return allowed
    disallowed = [org for org in requested if org not in allowed]
    if disallowed:
        raise MyappException('资源组 %s 不在当前用户可用资源组（%s）内' % (','.join(disallowed), ','.join(allowed)))
    return requested


def apply_org_constraint(node_selector, org):
    """把任务/Notebook 选择的 org 与 selector 里已有的 org 项取交集；org 为空 = 不改。"""
    required = split_orgs(org)
    if not required:
        return node_selector
    others = []
    existing = []
    for part in re.split(';|\n|\t', str(node_selector or '')):
        part = part.strip()
        if not part:
            continue
        key, _, value = part.partition('=')
        if key.strip() == 'org':
            existing = split_orgs(value)
        else:
            others.append(part)
    if existing:
        effective = [org_name for org_name in required if org_name in existing]
        if not effective:
            raise MyappException('资源组 %s 与项目组资源组 %s 无交集' % (','.join(required), ','.join(existing)))
    else:
        effective = required
    return ';'.join(others + ['org=' + ','.join(effective)])
