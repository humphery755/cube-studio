# Authentik 组同步客户端（环境受限档：真实 Authentik 部署就绪后联调）。
# 语义：平台项目组 ↔ Authentik 组 cube-<项目组名> 幂等对齐（建组/改名按 pk/成员增删），
# 供 Authentik SCIM Provider 推入 Label Studio 组注册表控制标注可见性。
# 改名锚定：建组时写 attributes.cube_project_id=<project.id>，改名按该属性过滤命中旧组后
# 按 pk PATCH 组名（不重建——防 SCIM 组注册表断链）；name 过滤作兜底（历史组无属性时）。
# 错误语义：Authentik 不可达/非 2xx → RuntimeError 显式上抛（铁律 8，禁静默丢同步）。
import logging

import requests

GROUP_PREFIX = 'cube-'
ATTR_PROJECT_ID = 'cube_project_id'
TIMEOUT_SECONDS = 10


class AuthentikClient:
    def __init__(self, base_url: str, token: str):
        self.base_url = base_url.rstrip('/')
        self.token = token

    def _request(self, method: str, path: str, json=None, params=None):
        url = '%s%s' % (self.base_url, path)
        try:
            resp = requests.request(
                method, url, json=json, params=params,
                headers={'Authorization': 'Bearer %s' % self.token},
                timeout=TIMEOUT_SECONDS,
            )
        except requests.RequestException as exc:
            raise RuntimeError('Authentik 不可达（%s %s）: %s' % (method, path, exc))
        if resp.status_code >= 400:
            snippet = str(resp.text or '')[:200]
            raise RuntimeError(
                'Authentik 请求失败（%s %s → %s）: %s' % (method, path, resp.status_code, snippet))
        return resp

    def _find_group_by_attr(self, project_id):
        # Authentik 2024.x GroupFilter 的 attributes 过滤取 JSON 形态：?attributes={"cube_project_id": N}
        import json as _json
        resp = self._request('GET', '/api/v3/core/groups/',
                             params={'attributes': _json.dumps({ATTR_PROJECT_ID: project_id})})
        rows = resp.json().get('results') or []
        for row in rows:
            # 过滤参数被忽略时会返回未过滤列表——必须校验锚点匹配，防止误改无关组
            if (row.get('attributes') or {}).get(ATTR_PROJECT_ID) == project_id:
                return row
        return None

    def _find_group(self, group_name: str):
        resp = self._request('GET', '/api/v3/core/groups/', params={'name': group_name})
        for row in (resp.json().get('results') or []):
            if row.get('name') == group_name:
                return row
        return None

    def _find_user(self, email: str):
        resp = self._request('GET', '/api/v3/core/users/', params={'email': email})
        rows = resp.json().get('results') or []
        return rows[0] if rows else None

    def sync_group(self, project_id, project_name: str, member_emails):
        """幂等对齐：attributes 锚定（改名）→ name 兜底 → 建组；成员按 email 增删对齐。"""
        try:
            self._sync_group_impl(project_id, project_name, member_emails)
        except RuntimeError as exc:
            raise RuntimeError('项目组「%s」同步失败: %s' % (project_name, exc))

    def _sync_group_impl(self, project_id, project_name: str, member_emails):
        group_name = GROUP_PREFIX + project_name
        row = self._find_group_by_attr(project_id) or self._find_group(group_name)
        if row is None:
            resp = self._request('POST', '/api/v3/core/groups/', json={
                'name': group_name, 'attributes': {ATTR_PROJECT_ID: project_id}})
            group_pk = resp.json()['pk']
        else:
            group_pk = row['pk']
            patch = {}
            if row.get('name') != group_name:
                patch['name'] = group_name
            # name 兜底命中的历史组缺锚点：补写（后续改名才能按锚点跟随，防重建漂移）
            if (row.get('attributes') or {}).get(ATTR_PROJECT_ID) != project_id:
                patch['attributes'] = {ATTR_PROJECT_ID: project_id}
            if patch:
                self._request('PATCH', '/api/v3/core/groups/%s/' % group_pk, json=patch)
        # 现状成员：Authentik GroupSerializer 的 users 是 PK int 列表，邮箱在 users_obj
        detail = self._request('GET', '/api/v3/core/groups/%s/' % group_pk).json()
        current = {(u.get('email') or '') for u in (detail.get('users_obj') or [])}
        target = {e for e in (member_emails or []) if e}
        for email in sorted(target - current):
            user = self._find_user(email)
            if user is None:
                self._request('POST', '/api/v3/core/users/',
                              json={'email': email, 'username': email, 'name': email})
                user = self._find_user(email)
            self._request('POST', '/api/v3/core/groups/%s/add_user/' % group_pk,
                          json={'pk': user['pk']})
        for email in sorted(current - target):
            user = self._find_user(email)
            if user is not None:
                self._request('POST', '/api/v3/core/groups/%s/remove_user/' % group_pk,
                              json={'pk': user['pk']})

    def delete_group(self, project_name: str) -> None:
        group_name = GROUP_PREFIX + project_name
        try:
            row = self._find_group(group_name)
            if row is not None:
                self._request('DELETE', '/api/v3/core/groups/%s/' % row['pk'])
        except RuntimeError as exc:
            raise RuntimeError('项目组「%s」删除组失败: %s' % (project_name, exc))


def get_client():
    """conf 未配置（任一为空）返回 None——调用方决定 skip（hooks WARN）或报错（命令）。"""
    from myapp import conf
    base_url = conf.get('AUTHENTIK_BASE_URL', '')
    token = conf.get('AUTHENTIK_API_TOKEN', '')
    if not base_url or not token:
        return None
    return AuthentikClient(base_url, token)


def _list_org_projects():
    """遍历项目组（Project type=org）与成员邮箱，返回 [(project_id, 项目组名, [邮箱, ...])]。"""
    from myapp import db
    from myapp.models.model_team import Project, Project_User
    from myapp.security import MyUser
    rows = db.session.query(Project).filter_by(type='org').all()
    result = []
    for project in rows:
        emails = []
        members = db.session.query(Project_User).filter_by(project=project).all()
        user_ids = [m.user_id for m in members]
        if user_ids:
            emails = [u.email for u in db.session.query(MyUser).filter(MyUser.id.in_(user_ids)).all()
                      if u.email]
        result.append((project.id, project.name, emails))
    return result


def sync_all_groups():
    """flask sync-authentik-groups 命令：全量幂等对齐（部署时执行一次，后续增量走 hooks）。"""
    client = get_client()
    if client is None:
        raise RuntimeError('未配置 AUTHENTIK_BASE_URL/AUTHENTIK_API_TOKEN，无法同步组')
    stats = {'groups': 0, 'members': 0}
    for project_id, name, emails in _list_org_projects():
        client.sync_group(project_id, name, emails)
        stats['groups'] += 1
        stats['members'] += len(emails)
    logging.getLogger(__name__).info('Authentik 组全量同步完成: %s', stats)
    return stats
