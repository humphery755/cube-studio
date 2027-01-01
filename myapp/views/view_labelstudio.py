"""WP-K 标注平台平台侧管理（L45-1~4、L45-9、L74-1）。

标注本体是 OSS Label Studio（独立仓库 ../label-studio，不在本仓复制）；平台只做两件事：
1. 平台独有状态（LS OSS 没有的能力）：项目组绑定与项目状态（label_project）、
   任务分配池（label_assignment）、审核结论/打分（label_review）、质量统计（label_quality）；
2. 薄代理 LS API（myapp/utils/label_studio_client.py）：项目 CRUD、成员角色、任务/导入/导出、
   标注分布 agreement、Source/Target Storage、webhook 配置。

权限：项目级操作按绑定平台项目组校验（admin 直通，非项目组成员 403）；LS 组织级成员/角色与
webhook 删除仅平台管理员可操作。LS 不可达/未配置 Token 显式上抛（500/502），不静默降级。
领域逻辑见 myapp/utils/label_studio_manage.py。
"""
import functools
import hmac
import logging

from flask import Response, g, jsonify, request
from flask_appbuilder.baseviews import expose_api
from flask_babel import lazy_gettext as _

from myapp import app, appbuilder, conf, db
from myapp.models.model_label_studio import (
    ASSIGNMENT_STATUSES, PROJECT_STATUSES, REVIEW_DECISIONS, PROJECT_STATUS_ANNOTATING,
    LabelAssignment, LabelProject, LabelQuality, LabelReview, recalculate_quality)
from myapp.models.model_team import Project
from myapp.utils.label_studio_client import (
    ORG_ROLES, LabelStudioAPIError, LabelStudioClient, LabelStudioConfigError, LabelStudioUnavailableError,
    validate_storage_type)
from myapp.utils.label_studio_manage import (
    ManageError, _assignment_dict, _assert_assignee_member, _assert_project_access,
    _fetch_all_ls_projects, _iter_ls_task_ids, _label_project_row, _member_project_ids, _parse_due_date,
    _plan_assignment, _project_summary, _quality_dict, _resolve_platform_project_id, _user_id,
    handle_webhook_event)

from .base import MyappFilter
from .baseApi import MyappModelRestApi
from .baseSQLA import MyappSQLAInterface as SQLAInterface

WEBHOOK_PATH = '/labelstudio_modelview/api/webhook'

# 允许代理更新到 LS 的项目字段（LS ProjectSerializer 可写字段白名单）
LS_PROJECT_UPDATABLE_FIELDS = ('title', 'description', 'label_config', 'is_published',
                               'maximum_annotations', 'expert_instruction', 'is_draft')


# ---------- 通用助手 ----------

def _current_user():
    user = getattr(g, 'user', None)
    if user is None or getattr(user, 'is_anonymous', False) or not getattr(user, 'is_authenticated', True):
        raise ManageError('未登录', 401)
    return user


def _require_admin(user):
    if not user.is_admin():
        raise ManageError('仅平台管理员可执行该操作', 403)


def _require_org_role(role):
    if role not in ORG_ROLES:
        raise ManageError('未知组织角色 %r（可选 %s）' % (role, '/'.join(ORG_ROLES)), 400)
    return role


def _request_json():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ManageError('请求体必须是 JSON 对象', 400)
    return data


def _int_arg(name, default):
    raw = request.args.get(name)
    if raw in (None, ''):
        return default
    try:
        return int(raw)
    except ValueError:
        raise ManageError('参数 %s 不是整数: %r' % (name, raw), 400)


def _api_action(func):
    """把领域异常映射为显式 JSON 错误响应（错误消息原样返回，不吞异常）。"""

    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        try:
            return func(self, *args, **kwargs)
        except ManageError as e:
            return self.response_error(e.status, message=str(e))
        except LabelStudioConfigError as e:
            logging.error('标注平台配置缺失: %s', e)
            return self.response_error(500, message=str(e))
        except LabelStudioAPIError as e:
            logging.error('标注平台 API 错误: %s', e)
            return self.response_error(502, message=str(e))
        except LabelStudioUnavailableError as e:
            logging.error('标注平台不可达: %s', e)
            return self.response_error(502, message=str(e))
        except ValueError as e:
            return self.response_error(400, message=str(e))

    return wrapper


# ---------- webhook 接收端点（纯 Flask 路由：不走 FAB 登录态，按查询参数 token 鉴权） ----------

def _webhook_authorized():
    expected = (conf.get('LABEL_STUDIO_WEBHOOK_TOKEN') or '').strip()
    provided = request.args.get('token', '')
    if not expected or not provided:
        return False
    return hmac.compare_digest(expected.encode('utf-8'), provided.encode('utf-8'))


@app.route(WEBHOOK_PATH, methods=['POST'])
def label_studio_webhook():
    """LS webhook 接收端点：token 查询参数缺失/不匹配/服务端未配置一律 403。"""
    if not _webhook_authorized():
        return jsonify({'status': 1, 'result': {},
                        'message': 'webhook token 缺失、不匹配或服务端未配置 LABEL_STUDIO_WEBHOOK_TOKEN'}), 403
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not payload.get('action'):
        return jsonify({'status': 1, 'result': {}, 'message': 'webhook 载荷必须是含 action 的 JSON 对象'}), 400
    result = handle_webhook_event(payload)
    return jsonify({'status': 0, 'message': 'success', 'result': result})


# ---------- FAB 列表过滤 ----------

class VisibleLabelProjectFilter(MyappFilter):
    """基础过滤：仅列出 admin 或所属平台项目组成员可见的标注项目绑定。"""

    def apply(self, query, value):
        user = getattr(g, 'user', None)
        if user is None or getattr(user, 'is_anonymous', False) or not getattr(user, 'is_authenticated', True):
            return query.filter(LabelProject.id < 0)
        if user.is_admin():
            return query
        project_ids = _member_project_ids(user)
        if not project_ids:
            return query.filter(LabelProject.id < 0)
        return query.filter(LabelProject.project_id.in_(project_ids))


class Labelstudio_ModelView(MyappModelRestApi):
    """标注管理：平台侧标注项目绑定（ls_project_id ↔ 平台项目组 + 状态），列表按项目组权限过滤。"""

    route_base = '/labelstudio_modelview/api'
    label_title = _('标注管理')
    datamodel = SQLAInterface(LabelProject)

    base_permissions = ['can_list', 'can_show']
    base_order = ('id', 'desc')
    order_columns = ['id']
    list_columns = ['ls_project_id', 'title', 'project', 'status', 'task_number', 'finished_task_number']
    show_columns = ['id', 'ls_project_id', 'title', 'project', 'status', 'task_number',
                    'finished_task_number', 'last_synced_on', 'expand', 'created_on', 'changed_on']
    search_columns = ['title']
    base_filters = [['ls_project_id', VisibleLabelProjectFilter, None]]
    label_columns = {
        'ls_project_id': _('标注项目 id'),
        'title': _('标注项目名称'),
        'project': _('平台项目组'),
        'status': _('状态'),
        'task_number': _('任务总数'),
        'finished_task_number': _('已完成任务数'),
        'last_synced_on': _('最近同步时间'),
        'expand': _('扩展参数'),
        'created_on': _('创建时间'),
        'changed_on': _('修改时间'),
    }

    # ---------- 项目 ----------

    @expose_api(description='标注项目列表（按平台项目组权限过滤）', url='/projects', methods=['GET'])
    @_api_action
    def ls_projects(self, **kwargs):
        user = _current_user()
        client = LabelStudioClient()
        items = _fetch_all_ls_projects(client)
        member_groups = _member_project_ids(user)
        summaries = []
        for item in items:
            if not isinstance(item, dict):
                continue
            bound = _label_project_row(item['id']) if item.get('id') is not None else None
            platform_project_id = _resolve_platform_project_id(bound, item)
            summary = _project_summary(item, bound, platform_project_id, user, member_groups)
            if summary is not None:
                summaries.append(summary)
        page = _int_arg('page', 1)
        page_size = _int_arg('page_size', 100)
        if page < 1 or page_size < 1:
            raise ManageError('page/page_size 必须为正整数', 400)
        start = (page - 1) * page_size
        return self.response(200, status=0, message='success',
                             result={'count': len(summaries), 'data': summaries[start:start + page_size]})

    @expose_api(description='创建标注项目并绑定平台项目组', url='/projects', methods=['POST'])
    @_api_action
    def create_ls_project(self, **kwargs):
        user = _current_user()
        data = _request_json()
        title = (data.get('title') or '').strip()
        if not title:
            raise ManageError('缺少项目名称 title', 400)
        if data.get('project_id') in (None, ''):
            raise ManageError('缺少平台项目组 project_id', 400)
        project_id = int(data['project_id'])
        if db.session.query(Project.id).filter_by(id=project_id).first() is None:
            raise ManageError('平台项目组 %s 不存在' % project_id, 404)
        if not user.is_admin() and project_id not in _member_project_ids(user):
            raise ManageError('非项目组成员，无权在该项目组创建标注项目', 403)
        client = LabelStudioClient()
        created = client.create_project(title, description=data.get('description') or '',
                                        label_config=data.get('label_config') or '<View></View>')
        if not isinstance(created, dict) or created.get('id') is None:
            raise ManageError('Label Studio 创建项目响应异常', 502)
        ls_project_id = int(created['id'])
        if _label_project_row(ls_project_id) is not None:
            raise ManageError('标注项目 %s 已有平台绑定，不能重复绑定' % ls_project_id, 400)
        bound = LabelProject(ls_project_id=ls_project_id, project_id=project_id, title=title[:200],
                             status=PROJECT_STATUS_ANNOTATING)
        db.session.add(bound)
        db.session.commit()
        result = dict(created)
        result.update({'platform_project_id': project_id, 'status': bound.status})
        return self.response(200, status=0, message='success', result=result)

    @expose_api(description='标注项目详情（代理 LS）', url='/projects/<int:ls_project_id>', methods=['GET'])
    @_api_action
    def ls_project_detail(self, ls_project_id, **kwargs):
        user = _current_user()
        client = LabelStudioClient()
        project_id, bound = _assert_project_access(user, ls_project_id, client=client)
        data = client.get_project(ls_project_id)
        if not isinstance(data, dict):
            raise ManageError('Label Studio 项目详情响应异常', 502)
        result = dict(data)
        result.update({'platform_project_id': project_id, 'platform_status': bound.status if bound else ''})
        return self.response(200, status=0, message='success', result=result)

    @expose_api(description='更新标注项目（代理 LS，可重绑平台项目组）',
                url='/projects/<int:ls_project_id>', methods=['PATCH'])
    @_api_action
    def update_ls_project(self, ls_project_id, **kwargs):
        user = _current_user()
        data = _request_json()
        client = LabelStudioClient()
        project_id, bound = _assert_project_access(user, ls_project_id, client=client)
        unknown = set(data) - set(LS_PROJECT_UPDATABLE_FIELDS) - {'platform_project_id'}
        if unknown:
            raise ManageError('不支持更新的字段: %s' % ','.join(sorted(unknown)), 400)
        fields = {key: data[key] for key in LS_PROJECT_UPDATABLE_FIELDS if key in data}
        updated = {}
        if fields:
            resp = client.update_project(ls_project_id, **fields)
            updated = resp if isinstance(resp, dict) else {}
        if 'platform_project_id' in data:
            new_project_id = int(data['platform_project_id'])
            if db.session.query(Project.id).filter_by(id=new_project_id).first() is None:
                raise ManageError('平台项目组 %s 不存在' % new_project_id, 404)
            if not user.is_admin() and new_project_id not in _member_project_ids(user):
                raise ManageError('非目标项目组成员，不能重绑标注项目', 403)
            bound.project_id = new_project_id
            project_id = new_project_id
        if 'title' in fields:
            bound.title = str(fields['title'])[:200]
        db.session.commit()
        result = dict(updated)
        result.update({'id': ls_project_id, 'platform_project_id': project_id})
        return self.response(200, status=0, message='success', result=result)

    @expose_api(description='删除标注项目（LS 与平台侧记录）',
                url='/projects/<int:ls_project_id>', methods=['DELETE'])
    @_api_action
    def delete_ls_project(self, ls_project_id, **kwargs):
        user = _current_user()
        client = LabelStudioClient()
        _assert_project_access(user, ls_project_id, client=client)
        client.delete_project(ls_project_id)
        for model in (LabelQuality, LabelReview, LabelAssignment):
            db.session.query(model).filter(model.ls_project_id == ls_project_id).delete()
        db.session.query(LabelProject).filter_by(ls_project_id=ls_project_id).delete()
        db.session.commit()
        return self.response(200, status=0, message='success', result={'id': ls_project_id, 'deleted': True})

    @expose_api(description='设置标注项目状态（标注中/暂停/完成）',
                url='/projects/<int:ls_project_id>/status', methods=['POST'])
    @_api_action
    def set_ls_project_status(self, ls_project_id, **kwargs):
        user = _current_user()
        data = _request_json()
        status = data.get('status')
        if status not in PROJECT_STATUSES:
            raise ManageError('未知项目状态 %r（可选 %s）' % (status, '/'.join(PROJECT_STATUSES)), 400)
        client = LabelStudioClient()
        project_id, bound = _assert_project_access(user, ls_project_id, client=client)
        ls_resp = client.set_project_status(ls_project_id, status)
        bound.status = status
        db.session.commit()
        result = {'ls_project_id': ls_project_id, 'status': status, 'platform_project_id': project_id,
                  'is_published': status == PROJECT_STATUS_ANNOTATING}
        if isinstance(ls_resp, dict):
            result['ls_response'] = ls_resp
        return self.response(200, status=0, message='success', result=result)

    # ---------- 任务 / 导出 / 标注分布 ----------

    @expose_api(description='标注任务列表（代理 LS）', url='/projects/<int:ls_project_id>/tasks', methods=['GET'])
    @_api_action
    def ls_project_tasks(self, ls_project_id, **kwargs):
        user = _current_user()
        client = LabelStudioClient()
        _assert_project_access(user, ls_project_id, client=client)
        data = client.list_tasks(ls_project_id, page=_int_arg('page', None), page_size=_int_arg('page_size', None))
        return self.response(200, status=0, message='success', result=data)

    @expose_api(description='导入标注任务（代理 LS 导入）', url='/projects/<int:ls_project_id>/tasks', methods=['POST'])
    @_api_action
    def import_ls_tasks(self, ls_project_id, **kwargs):
        user = _current_user()
        data = _request_json()
        tasks = data.get('tasks')
        if not isinstance(tasks, list) or not tasks:
            raise ManageError('缺少非空任务数组 tasks', 400)
        client = LabelStudioClient()
        _assert_project_access(user, ls_project_id, client=client)
        resp = client.import_tasks(ls_project_id, tasks)
        return self.response(200, status=0, message='success', result=resp)

    @expose_api(description='任务标注分布/一致性（复用 LS agreement 端点）',
                url='/projects/<int:ls_project_id>/tasks/<int:ls_task_id>/agreement', methods=['GET'])
    @_api_action
    def ls_task_agreement(self, ls_project_id, ls_task_id, **kwargs):
        user = _current_user()
        client = LabelStudioClient()
        _assert_project_access(user, ls_project_id, client=client)
        data = client.task_agreement(ls_task_id)
        return self.response(200, status=0, message='success', result=data)

    @expose_api(description='导出标注结果（代理 LS export）',
                url='/projects/<int:ls_project_id>/export', methods=['GET'])
    @_api_action
    def export_ls_project(self, ls_project_id, **kwargs):
        user = _current_user()
        client = LabelStudioClient()
        _assert_project_access(user, ls_project_id, client=client)
        export_type = request.args.get('export_type', 'JSON')
        download_all = request.args.get('download_all_tasks', 'true').lower() not in ('false', '0', 'no')
        content = client.export_project(ls_project_id, export_type=export_type, download_all_tasks=download_all)
        return Response(content, status=200, mimetype='application/json')

    # ---------- 成员与角色 ----------

    @expose_api(description='标注项目成员列表（代理 LS）',
                url='/projects/<int:ls_project_id>/members', methods=['GET'])
    @_api_action
    def list_members(self, ls_project_id, **kwargs):
        user = _current_user()
        client = LabelStudioClient()
        _assert_project_access(user, ls_project_id, client=client)
        return self.response(200, status=0, message='success', result=client.list_project_members(ls_project_id))

    @expose_api(description='添加标注项目成员（代理 LS）',
                url='/projects/<int:ls_project_id>/members', methods=['POST'])
    @_api_action
    def add_member(self, ls_project_id, **kwargs):
        user = _current_user()
        data = _request_json()
        if data.get('user_id') in (None, ''):
            raise ManageError('缺少 LS 用户 id user_id', 400)
        client = LabelStudioClient()
        _assert_project_access(user, ls_project_id, client=client)
        member = client.add_project_member(ls_project_id, int(data['user_id']))
        return self.response(200, status=0, message='success', result=member)

    @expose_api(description='移除标注项目成员（代理 LS）',
                url='/projects/<int:ls_project_id>/members/<int:member_pk>', methods=['DELETE'])
    @_api_action
    def remove_member(self, ls_project_id, member_pk, **kwargs):
        user = _current_user()
        client = LabelStudioClient()
        _assert_project_access(user, ls_project_id, client=client)
        client.remove_project_member(ls_project_id, member_pk)
        return self.response(200, status=0, message='success', result={'id': member_pk, 'removed': True})

    @expose_api(description='标注组织成员列表（代理 LS，仅管理员）',
                url='/organizations/<int:org_id>/members', methods=['GET'])
    @_api_action
    def list_org_members(self, org_id, **kwargs):
        user = _current_user()
        _require_admin(user)
        client = LabelStudioClient()
        return self.response(200, status=0, message='success', result=client.list_org_members(org_id))

    @expose_api(description='添加标注组织成员（代理 LS，仅管理员）',
                url='/organizations/<int:org_id>/members', methods=['POST'])
    @_api_action
    def add_org_member(self, org_id, **kwargs):
        user = _current_user()
        _require_admin(user)
        data = _request_json()
        role = _require_org_role(data.get('role', 'annotator'))
        client = LabelStudioClient()
        params = {'role': role}
        if data.get('user_id') is not None:
            params['user_id'] = data['user_id']
        if data.get('email'):
            params['email'] = data['email']
        member = client.add_org_member(org_id, **params)
        return self.response(200, status=0, message='success', result=member)

    @expose_api(description='修改标注组织成员角色（代理 LS，仅管理员）',
                url='/organizations/<int:org_id>/members/<int:user_pk>/role', methods=['PATCH'])
    @_api_action
    def set_org_member_role(self, org_id, user_pk, **kwargs):
        user = _current_user()
        _require_admin(user)
        data = _request_json()
        role = _require_org_role(data.get('role'))
        client = LabelStudioClient()
        member = client.set_org_member_role(org_id, user_pk, role)
        return self.response(200, status=0, message='success', result=member)

    # ---------- 存储（Source / Target Storage） ----------

    @expose_api(description='标注存储列表（Source/Target Storage，代理 LS）',
                url='/projects/<int:ls_project_id>/storages', methods=['GET'])
    @_api_action
    def list_storages(self, ls_project_id, **kwargs):
        user = _current_user()
        client = LabelStudioClient()
        _assert_project_access(user, ls_project_id, client=client)
        return self.response(200, status=0, message='success', result={
            'import': client.list_storages(ls_project_id),
            'export': client.list_storages(ls_project_id, export=True),
        })

    @expose_api(description='创建标注存储（Source/Target Storage，代理 LS）',
                url='/projects/<int:ls_project_id>/storages', methods=['POST'])
    @_api_action
    def create_storage(self, ls_project_id, **kwargs):
        user = _current_user()
        data = _request_json()
        payload = data.get('payload')
        if not isinstance(payload, dict):
            raise ManageError('缺少存储配置对象 payload', 400)
        if 'project' in payload and str(payload['project']) != str(ls_project_id):
            raise ManageError('存储配置的 project 与 URL 中的标注项目不一致', 400)
        payload = dict(payload)
        payload['project'] = ls_project_id
        storage_type = validate_storage_type(data.get('storage_type'))
        client = LabelStudioClient()
        _assert_project_access(user, ls_project_id, client=client)
        created = client.create_storage(storage_type, payload, export=bool(data.get('export', False)))
        return self.response(200, status=0, message='success', result=created)

    @expose_api(description='同步标注存储（代理 LS）',
                url='/projects/<int:ls_project_id>/storages/<storage_type>/<int:storage_id>/sync',
                methods=['POST'])
    @_api_action
    def sync_storage(self, ls_project_id, storage_type, storage_id, **kwargs):
        user = _current_user()
        data = request.get_json(silent=True) or {}
        validate_storage_type(storage_type)
        client = LabelStudioClient()
        _assert_project_access(user, ls_project_id, client=client)
        result = client.sync_storage(storage_type, storage_id, export=bool(data.get('export', False)))
        return self.response(200, status=0, message='success', result=result)

    @expose_api(description='删除标注存储（代理 LS）',
                url='/projects/<int:ls_project_id>/storages/<storage_type>/<int:storage_id>',
                methods=['DELETE'])
    @_api_action
    def delete_storage(self, ls_project_id, storage_type, storage_id, **kwargs):
        user = _current_user()
        export = request.args.get('export', 'false').lower() in ('true', '1', 'yes')
        validate_storage_type(storage_type)
        client = LabelStudioClient()
        _assert_project_access(user, ls_project_id, client=client)
        client.delete_storage(storage_type, storage_id, export=export)
        return self.response(200, status=0, message='success', result={'id': storage_id, 'deleted': True})

    # ---------- webhook 配置 ----------

    @expose_api(description='标注 webhook 列表（代理 LS）',
                url='/projects/<int:ls_project_id>/webhooks', methods=['GET'])
    @_api_action
    def list_webhooks(self, ls_project_id, **kwargs):
        user = _current_user()
        client = LabelStudioClient()
        _assert_project_access(user, ls_project_id, client=client)
        return self.response(200, status=0, message='success',
                             result=client.list_webhooks(project_id=ls_project_id))

    @expose_api(description='创建标注 webhook（代理 LS）',
                url='/projects/<int:ls_project_id>/webhooks', methods=['POST'])
    @_api_action
    def create_webhook(self, ls_project_id, **kwargs):
        user = _current_user()
        data = _request_json()
        url = (data.get('url') or '').strip()
        if not url:
            raise ManageError('创建 webhook 需要回调地址 url', 400)
        client = LabelStudioClient()
        _assert_project_access(user, ls_project_id, client=client)
        created = client.create_webhook(url, project_id=ls_project_id, actions=data.get('actions'),
                                        send_payload=data.get('send_payload', True))
        return self.response(200, status=0, message='success', result=created)

    @expose_api(description='删除标注 webhook（代理 LS，仅管理员）',
                url='/webhooks/<int:webhook_id>', methods=['DELETE'])
    @_api_action
    def delete_webhook(self, webhook_id, **kwargs):
        user = _current_user()
        _require_admin(user)
        client = LabelStudioClient()
        client.delete_webhook(webhook_id)
        return self.response(200, status=0, message='success', result={'id': webhook_id, 'deleted': True})

    # ---------- 任务分配 ----------

    @expose_api(description='批量分配标注任务（按人指定任务 / 按数量从任务池分发）',
                url='/projects/<int:ls_project_id>/assign', methods=['POST'])
    @_api_action
    def assign_tasks(self, ls_project_id, **kwargs):
        user = _current_user()
        data = _request_json()
        task_ids = data.get('task_ids')
        count = data.get('count')
        assignee_ids = data.get('assignee_ids')
        if assignee_ids is None and data.get('assignee_id') is not None:
            assignee_ids = [data.get('assignee_id')]
        if not isinstance(assignee_ids, list) or not assignee_ids:
            raise ManageError('缺少指派用户 assignee_id 或 assignee_ids', 400)
        if not task_ids and not count:
            raise ManageError('缺少分配来源：task_ids（指定任务）或 count（按数量）', 400)
        if task_ids is not None and count is not None:
            raise ManageError('task_ids 与 count 不能同时指定', 400)
        if task_ids is not None and (not isinstance(task_ids, list) or not task_ids):
            raise ManageError('task_ids 必须为非空整数数组', 400)
        if count is not None:
            try:
                count = int(count)
            except (TypeError, ValueError):
                raise ManageError('count 必须为正整数', 400)
            if count <= 0:
                raise ManageError('count 必须为正整数', 400)
        assignee_ids = [int(a) for a in assignee_ids]
        due_date = _parse_due_date(data.get('due_date'))
        client = LabelStudioClient()
        project_id, bound = _assert_project_access(user, ls_project_id, client=client)
        for assignee_id in assignee_ids:
            _assert_assignee_member(assignee_id, project_id)

        if task_ids is not None:
            task_ids = [int(t) for t in task_ids]
            for task_id in task_ids:
                task = client.get_task(task_id)
                if not isinstance(task, dict) or int(task.get('project') or 0) != int(ls_project_id):
                    raise ManageError('任务 %s 不属于标注项目 %s' % (task_id, ls_project_id), 400)
            plans = [(task_id, assignee_ids[0], _plan_assignment(ls_project_id, task_id, assignee_ids[0], due_date))
                     for task_id in task_ids]
            requested = len(task_ids)
        else:
            existing_ids = {row[0] for row in db.session.query(LabelAssignment.ls_task_id)
                            .filter_by(ls_project_id=ls_project_id).all()}
            task_ids = []
            for task_id in _iter_ls_task_ids(client, ls_project_id):
                if task_id in existing_ids:
                    continue
                task_ids.append(task_id)
                if len(task_ids) >= count:
                    break
            if not task_ids:
                raise ManageError('标注项目 %s 没有未分配的标注任务' % ls_project_id, 400)
            plans = [(task_id, assignee_ids[index % len(assignee_ids)],
                      _plan_assignment(ls_project_id, task_id, assignee_ids[index % len(assignee_ids)], due_date))
                     for index, task_id in enumerate(task_ids)]
            requested = count

        rows = []
        for task_id, assignee_id, existing in plans:
            if existing is None:
                row = LabelAssignment(ls_project_id=ls_project_id, ls_task_id=task_id,
                                      assignee_id=assignee_id, status='assigned', due_date=due_date)
                db.session.add(row)
            else:
                row = existing
                row.assignee_id = assignee_id
                row.status = 'assigned'
                row.due_date = due_date
            rows.append(row)
        if any(existing is not None for _, _, existing in plans):
            db.session.flush()
            recalculate_quality(ls_project_id)
        db.session.commit()
        return self.response(200, status=0, message='success', result={
            'count': len(rows), 'requested': requested, 'task_ids': task_ids,
            'assignments': [_assignment_dict(row) for row in rows],
        })

    @expose_api(description='释放标注任务分配', url='/projects/<int:ls_project_id>/release', methods=['POST'])
    @_api_action
    def release_tasks(self, ls_project_id, **kwargs):
        user = _current_user()
        data = _request_json()
        task_ids = data.get('task_ids')
        if not isinstance(task_ids, list) or not task_ids:
            raise ManageError('缺少待释放任务 task_ids', 400)
        _assert_project_access(user, ls_project_id)
        rows = (db.session.query(LabelAssignment)
                .filter(LabelAssignment.ls_project_id == ls_project_id,
                        LabelAssignment.ls_task_id.in_([int(t) for t in task_ids])).all())
        blocked = [row.ls_task_id for row in rows if row.status in ('submitted', 'reviewed')]
        if blocked:
            raise ManageError('任务 %s 已提交/已审核，不能释放' % ','.join(str(t) for t in blocked), 400)
        released = [row.ls_task_id for row in rows]
        for row in rows:
            db.session.delete(row)
        if released:
            db.session.flush()
            recalculate_quality(ls_project_id)
        db.session.commit()
        return self.response(200, status=0, message='success',
                             result={'count': len(released), 'task_ids': released})

    @expose_api(description='任务分配列表', url='/projects/<int:ls_project_id>/assignments', methods=['GET'])
    @_api_action
    def list_assignments(self, ls_project_id, **kwargs):
        user = _current_user()
        _assert_project_access(user, ls_project_id)
        query = db.session.query(LabelAssignment).filter_by(ls_project_id=ls_project_id)
        assignee_id = _int_arg('assignee_id', None)
        if assignee_id is not None:
            query = query.filter_by(assignee_id=assignee_id)
        status = request.args.get('status')
        if status:
            if status not in ASSIGNMENT_STATUSES:
                raise ManageError('未知分配状态 %r' % status, 400)
            query = query.filter_by(status=status)
        rows = query.order_by(LabelAssignment.ls_task_id.asc()).all()
        return self.response(200, status=0, message='success',
                             result={'count': len(rows), 'data': [_assignment_dict(row) for row in rows]})

    # ---------- 审核与质量 ----------

    @expose_api(description='审核标注任务（通过/驳回/打分，回写 LS reviewed）',
                url='/projects/<int:ls_project_id>/review', methods=['POST'])
    @_api_action
    def review_task(self, ls_project_id, **kwargs):
        user = _current_user()
        data = _request_json()
        if data.get('task_id') in (None, ''):
            raise ManageError('缺少任务 id task_id', 400)
        task_id = int(data['task_id'])
        decision = data.get('decision')
        if decision not in REVIEW_DECISIONS:
            raise ManageError('未知审核结论 %r（可选 %s）' % (decision, '/'.join(REVIEW_DECISIONS)), 400)
        score = data.get('score')
        if score is not None:
            try:
                score = float(score)
            except (TypeError, ValueError):
                raise ManageError('score 必须为 0-100 的数字', 400)
            if score < 0 or score > 100:
                raise ManageError('score 必须在 0-100 之间', 400)
        comment = data.get('comment') or ''
        client = LabelStudioClient()
        _assert_project_access(user, ls_project_id, client=client)

        assignment = (db.session.query(LabelAssignment)
                      .filter_by(ls_project_id=ls_project_id, ls_task_id=task_id).first())
        if assignment is None:
            raise ManageError('任务 %s 没有分配记录，不能审核' % task_id, 400)
        if assignment.assignee_id == _user_id(user):
            raise ManageError('不能审核自己标注的任务', 403)
        if assignment.status != 'submitted':
            raise ManageError('任务 %s 当前状态为 %s，仅已提交（submitted）任务可审核'
                              % (task_id, assignment.status), 400)

        if data.get('annotation_id') is not None:
            annotation_id = int(data['annotation_id'])
            annotation = client.get_annotation(annotation_id)
            if not isinstance(annotation, dict) or int(annotation.get('task') or 0) != task_id:
                raise ManageError('标注 %s 不属于任务 %s' % (annotation_id, task_id), 400)
        else:
            annotations = client.list_annotations(task_id)
            if not isinstance(annotations, list):
                raise ManageError('Label Studio 标注列表响应异常', 502)
            active = [item for item in annotations if isinstance(item, dict) and not item.get('was_cancelled')]
            if not active:
                raise ManageError('任务 %s 尚无标注，无法审核' % task_id, 400)
            if len(active) > 1:
                raise ManageError('任务 %s 存在多条标注，请显式指定 annotation_id' % task_id, 400)
            annotation_id = int(active[0]['id'])

        # 先回写 LS：失败直接上抛（平台侧不落审核记录，保证可重试且不产生半成品）
        client.review_annotation(annotation_id, decision == 'approved')

        review = LabelReview(ls_project_id=ls_project_id, ls_task_id=task_id, ls_annotation_id=annotation_id,
                             assignee_id=assignment.assignee_id, reviewer_id=_user_id(user),
                             decision=decision, score=score, comment=comment)
        db.session.add(review)
        assignment.status = 'reviewed'
        db.session.flush()
        quality_rows = recalculate_quality(ls_project_id)
        db.session.commit()
        quality = next((row for row in quality_rows if row.user_id == assignment.assignee_id), None)
        return self.response(200, status=0, message='success', result={
            'review': {
                'id': review.id, 'ls_project_id': ls_project_id, 'ls_task_id': task_id,
                'ls_annotation_id': annotation_id, 'assignee_id': review.assignee_id,
                'reviewer_id': review.reviewer_id, 'decision': decision, 'score': score, 'comment': comment,
            },
            'assignment_status': assignment.status,
            'quality': _quality_dict(quality) if quality is not None else None,
        })

    @expose_api(description='标注质量统计查询', url='/projects/<int:ls_project_id>/quality', methods=['GET'])
    @_api_action
    def list_quality(self, ls_project_id, **kwargs):
        user = _current_user()
        _assert_project_access(user, ls_project_id)
        query = db.session.query(LabelQuality).filter_by(ls_project_id=ls_project_id)
        user_id = _int_arg('user_id', None)
        if user_id is not None:
            query = query.filter_by(user_id=user_id)
        rows = query.order_by(LabelQuality.id.asc()).all()
        return self.response(200, status=0, message='success',
                             result={'count': len(rows), 'data': [_quality_dict(row) for row in rows]})


appbuilder.add_api(Labelstudio_ModelView)
