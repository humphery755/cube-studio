"""Label Studio REST API 客户端（WP-K 标注平台平台侧管理）。

端点契约核对自部署的 LS fork 源码（../label-studio/label_studio）：
- 鉴权头 `Authorization: Token <token>`（bootstrap_idp.py、projects/api.py 一致）；
- 项目 `/api/projects/`（分页 page/page_size，max 100）；状态列不存在，标注中=is_published True，暂停/完成=False；
- 任务 `/api/tasks/?project=<id>`；导入 `POST /api/projects/<id>/import?return_task_ids=true`（同步返回 task_ids）；
- 标注 `/api/tasks/<id>/annotations/`、`/api/annotations/<id>/`；
- 组织成员与角色 `/api/iam/organizations/<pk>/members/`，项目成员 `/api/projects/<pk>/iam/members/`；
- webhook `/api/webhooks/`；存储 `/api/storages/`；导出 `GET /api/projects/<id>/export`。

错误语义：配置缺失（LABEL_STUDIO_HOST / LABEL_STUDIO_API_TOKEN）→ LabelStudioConfigError；
不可达 → LabelStudioUnavailableError；非 2xx / 非 JSON / 回写未生效 → LabelStudioAPIError。全部显式上抛。
"""
import re

import requests

from myapp import conf

DEFAULT_TIMEOUT = 15

STATUS_ANNOTATING = 'annotating'
STATUS_PAUSED = 'paused'
STATUS_COMPLETED = 'completed'
PROJECT_STATUSES = (STATUS_ANNOTATING, STATUS_PAUSED, STATUS_COMPLETED)

ORG_ROLES = ('admin', 'annotator')

# LS 存储类型即 URL 路径段（s3/azure/gcs/redis/localfiles），只放行路径安全的类型名
_STORAGE_TYPE_RE = re.compile(r'^[a-z0-9_]+$')


class LabelStudioError(RuntimeError):
    """Label Studio 对接错误基类。"""


class LabelStudioConfigError(LabelStudioError):
    """对接配置缺失（服务地址 / API Token）。"""


class LabelStudioUnavailableError(LabelStudioError):
    """Label Studio 不可达（连接失败 / 超时）。"""


class LabelStudioAPIError(LabelStudioError):
    """Label Studio 返回非 2xx、非 JSON，或请求未被 LS 实际接受。"""

    def __init__(self, message, status_code=None, body=None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


def validate_storage_type(storage_type):
    """存储类型即 LS URL 路径段，只放行路径安全的类型名。"""
    if not isinstance(storage_type, str) or not _STORAGE_TYPE_RE.match(storage_type):
        raise ValueError('非法存储类型 %r' % (storage_type,))
    return storage_type


class LabelStudioClient:
    def __init__(self, base_url=None, token=None, timeout=DEFAULT_TIMEOUT):
        base_url = (base_url if base_url is not None else conf.get('LABEL_STUDIO_HOST') or '').strip()
        token = (token if token is not None else conf.get('LABEL_STUDIO_API_TOKEN') or '').strip()
        if not base_url:
            raise LabelStudioConfigError('标注平台未配置服务地址 LABEL_STUDIO_HOST')
        if not token:
            raise LabelStudioConfigError('标注平台未配置 API Token LABEL_STUDIO_API_TOKEN')
        self.base_url = base_url.rstrip('/')
        self.token = token
        self.timeout = timeout

    def _request(self, method, path, params=None, json=None, raw=False):
        url = self.base_url + path
        try:
            sender = getattr(requests, method.lower())
            resp = sender(
                url, params=params, json=json,
                headers={'Authorization': 'Token %s' % self.token}, timeout=self.timeout)
        except requests.RequestException as e:
            raise LabelStudioUnavailableError('Label Studio 不可达（%s %s）: %s' % (method, url, e))
        if resp.status_code // 100 != 2:
            raise LabelStudioAPIError(
                'Label Studio 请求失败（%s %s）: HTTP %s %s' % (method, path, resp.status_code, (resp.text or '')[:300]),
                status_code=resp.status_code, body=resp.text)
        if raw:
            return resp
        if not resp.content:
            return {}
        try:
            return resp.json()
        except ValueError:
            raise LabelStudioAPIError(
                'Label Studio 响应不是 JSON（%s %s）: %s' % (method, path, (resp.text or '')[:300]),
                status_code=resp.status_code, body=resp.text)

    # ---------- 项目 ----------
    def list_projects(self, page=None, page_size=None):
        params = {}
        if page is not None:
            params['page'] = page
        if page_size is not None:
            params['page_size'] = page_size
        return self._request('GET', '/api/projects/', params=params or None)

    def get_project(self, project_id):
        return self._request('GET', '/api/projects/%d/' % int(project_id))

    def create_project(self, title, description='', label_config='<View></View>'):
        if not (title or '').strip():
            raise ValueError('创建标注项目需要项目名称 title')
        return self._request('POST', '/api/projects/', json={
            'title': title, 'description': description or '', 'label_config': label_config or '<View></View>'})

    def update_project(self, project_id, **fields):
        if not fields:
            raise ValueError('更新标注项目需要至少一个待更新字段')
        return self._request('PATCH', '/api/projects/%d/' % int(project_id), json=fields)

    def delete_project(self, project_id):
        return self._request('DELETE', '/api/projects/%d/' % int(project_id))

    def set_project_status(self, project_id, status):
        """平台侧项目状态同步到 LS：标注中=发布给标注员（is_published True），暂停/完成=下线。

        部署的 LS fork 项目模型没有独立状态列，平台侧 label_project.status 是权威状态，
        LS 侧只有 is_published 可写（ProjectSerializer 字段，projects/models.py:316）。
        """
        if status not in PROJECT_STATUSES:
            raise ValueError('未知项目状态 %r（可选 %s）' % (status, '/'.join(PROJECT_STATUSES)))
        return self.update_project(project_id, is_published=(status == STATUS_ANNOTATING))

    # ---------- 任务 ----------
    def import_tasks(self, project_id, tasks):
        """导入任务（JSON 数组）；要求 LS 同步返回 task_ids，否则平台无法把任务落到分配记录，显式报错。"""
        if not isinstance(tasks, list) or not tasks:
            raise ValueError('导入任务需要非空的任务数组')
        resp = self._request('POST', '/api/projects/%d/import' % int(project_id),
                             params={'return_task_ids': 'true'}, json=tasks)
        if not isinstance(resp, dict) or not isinstance(resp.get('task_ids'), list):
            raise LabelStudioAPIError('Label Studio 导入任务未返回 task_ids（异步导入或响应异常）: %r' % (resp,))
        return resp

    def list_tasks(self, project_id, page=None, page_size=None):
        params = {'project': int(project_id)}
        if page is not None:
            params['page'] = page
        if page_size is not None:
            params['page_size'] = page_size
        return self._request('GET', '/api/tasks/', params=params)

    def get_task(self, task_id):
        return self._request('GET', '/api/tasks/%d/' % int(task_id))

    def task_agreement(self, task_id):
        """复用 LS 的任务标注分布/一致性端点（tasks/api.py:TaskAgreementAPI，OSS 版只算分布，
        agreement_score 仅 LSE 预计算后返回）。"""
        return self._request('GET', '/api/tasks/%d/agreement/' % int(task_id))

    def task_summary(self, task_id):
        """复用 LS 的任务汇总端点（tasks/api.py:TaskSummaryAPI：分布 + 标注人信息）。"""
        return self._request('GET', '/api/tasks/%d/summary/' % int(task_id))

    # ---------- 标注 ----------
    def list_annotations(self, task_id):
        return self._request('GET', '/api/tasks/%d/annotations/' % int(task_id))

    def get_annotation(self, annotation_id):
        return self._request('GET', '/api/annotations/%d/' % int(annotation_id))

    def create_annotation(self, task_id, result, completed_by=None, was_cancelled=False):
        payload = {'result': result, 'was_cancelled': bool(was_cancelled)}
        if completed_by is not None:
            payload['completed_by'] = int(completed_by)
        return self._request('POST', '/api/tasks/%d/annotations/' % int(task_id), json=payload)

    def review_annotation(self, annotation_id, approved):
        """审核结果回写标注：PATCH /api/annotations/<id>/。

        同时携带 reviewed（LS 商业版字段）与 last_action（accepted/rejected，部署 fork 原生字段
        tasks/models.py:804），响应必须至少回显其一且与请求一致；LS 静默忽略未知字段不算写入成功。
        """
        action = 'accepted' if approved else 'rejected'
        resp = self._request('PATCH', '/api/annotations/%d/' % int(annotation_id),
                             json={'reviewed': bool(approved), 'last_action': action})
        if not isinstance(resp, dict):
            raise LabelStudioAPIError('标注审核回写响应异常: %r' % (resp,))
        if 'reviewed' in resp:
            if bool(resp['reviewed']) != bool(approved):
                raise LabelStudioAPIError('标注审核回写未生效：响应 reviewed=%r，请求 %r' % (resp['reviewed'], approved))
            return resp
        if resp.get('last_action') == action:
            return resp
        raise LabelStudioAPIError(
            '标注审核回写未被 Label Studio 接受（响应未回显 reviewed / last_action=%s）: %r' % (action, resp))

    # ---------- 成员与角色 ----------
    def list_org_members(self, org_id):
        return self._request('GET', '/api/iam/organizations/%d/members/' % int(org_id))

    def add_org_member(self, org_id, role='annotator', user_id=None, email=None):
        if role not in ORG_ROLES:
            raise ValueError('未知组织角色 %r（可选 %s）' % (role, '/'.join(ORG_ROLES)))
        payload = {'role': role}
        if user_id is not None:
            payload['user_id'] = int(user_id)
        elif email:
            payload['email'] = email
        else:
            raise ValueError('添加组织成员需要 user_id 或 email')
        return self._request('POST', '/api/iam/organizations/%d/members/' % int(org_id), json=payload)

    def set_org_member_role(self, org_id, user_pk, role):
        if role not in ORG_ROLES:
            raise ValueError('未知组织角色 %r（可选 %s）' % (role, '/'.join(ORG_ROLES)))
        return self._request('PATCH', '/api/iam/organizations/%d/members/%d/role/' % (int(org_id), int(user_pk)),
                             json={'role': role})

    def list_project_members(self, project_id):
        return self._request('GET', '/api/projects/%d/iam/members/' % int(project_id))

    def add_project_member(self, project_id, user_id):
        return self._request('POST', '/api/projects/%d/iam/members/' % int(project_id),
                             json={'user_id': int(user_id)})

    def remove_project_member(self, project_id, member_pk):
        return self._request('DELETE', '/api/projects/%d/iam/members/%d/' % (int(project_id), int(member_pk)))

    # ---------- webhook ----------
    def list_webhooks(self, project_id=None):
        params = {'project': int(project_id)} if project_id is not None else None
        return self._request('GET', '/api/webhooks/', params=params)

    def create_webhook(self, url, project_id=None, actions=None, send_payload=True, headers=None, is_active=True):
        if not (url or '').strip():
            raise ValueError('创建 webhook 需要回调地址 url')
        payload = {
            'url': url,
            'send_payload': bool(send_payload),
            'send_for_all_actions': not actions,
            'headers': headers or {},
            'is_active': bool(is_active),
        }
        if project_id is not None:
            payload['project'] = int(project_id)
        if actions:
            payload['actions'] = list(actions)
        return self._request('POST', '/api/webhooks/', json=payload)

    def update_webhook(self, webhook_id, **fields):
        if not fields:
            raise ValueError('更新 webhook 需要至少一个待更新字段')
        return self._request('PATCH', '/api/webhooks/%d/' % int(webhook_id), json=fields)

    def delete_webhook(self, webhook_id):
        return self._request('DELETE', '/api/webhooks/%d/' % int(webhook_id))

    def webhook_actions(self):
        return self._request('GET', '/api/webhooks/info/')

    # ---------- 存储（Source / Target Storage） ----------

    def list_storages(self, project_id, export=False):
        return self._request('GET', '/api/storages/export' if export else '/api/storages/',
                             params={'project': int(project_id)})

    def create_storage(self, storage_type, payload, export=False):
        storage_type = validate_storage_type(storage_type)
        path = '/api/storages/export/%s' % storage_type if export else '/api/storages/%s/' % storage_type
        return self._request('POST', path, json=payload)

    def delete_storage(self, storage_type, storage_id, export=False):
        storage_type = validate_storage_type(storage_type)
        path = '/api/storages/export/%s/%d' % (storage_type, int(storage_id)) if export \
            else '/api/storages/%s/%d' % (storage_type, int(storage_id))
        return self._request('DELETE', path)

    def sync_storage(self, storage_type, storage_id, export=False):
        storage_type = validate_storage_type(storage_type)
        path = '/api/storages/export/%s/%d/sync' % (storage_type, int(storage_id)) if export \
            else '/api/storages/%s/%d/sync' % (storage_type, int(storage_id))
        return self._request('POST', path)

    # ---------- 导出 ----------
    def export_project(self, project_id, export_type='JSON', download_all_tasks=True):
        """导出标注结果，返回原始响应内容（字节）。"""
        resp = self._request('GET', '/api/projects/%d/export' % int(project_id), params={
            'exportType': export_type,
            'download_all_tasks': 'true' if download_all_tasks else 'false',
        }, raw=True)
        return resp.content
