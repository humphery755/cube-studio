"""标注平台平台侧管理领域逻辑（WP-K）：项目组权限解析、任务分配计划、质量统计与 webhook 事件处理。

从 myapp/views/view_labelstudio.py 拆出（模块化铁律：单文件 <= 1000 行）；视图层只保留端点与响应封装。
"""
import datetime

from myapp import db
from myapp.models.model_label_studio import (
    LabelAssignment, LabelProject, LabelQuality, LabelReview, PROJECT_STATUS_ANNOTATING, PROJECT_STATUS_COMPLETED,
    recalculate_quality)
from myapp.models.model_team import Project, Project_User
from myapp.security import MyUser
from myapp.utils.label_studio_client import LabelStudioClient

# 遍历 LS 列表的分页保护（超出显式报错，不静默截断）
LIST_MAX_PAGES = 50
TASK_FETCH_PAGE_SIZE = 100


class ManageError(Exception):
    """平台侧业务/权限错误：status 为 HTTP 状态码，message 原样返回调用方。"""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _user_id(user):
    """当前用户主键（FAB User.get_id() 返回字符串，这里统一转 int）。"""
    return int(user.get_id())


def _member_project_ids(user):
    """用户所属平台项目组 id 集合（Project_User，仅 type=org）。"""
    rows = (db.session.query(Project_User.project_id)
            .join(Project, Project.id == Project_User.project_id)
            .filter(Project_User.user_id == _user_id(user), Project.type == 'org').all())
    return {row[0] for row in rows}


def _label_project_row(ls_project_id):
    return db.session.query(LabelProject).filter_by(ls_project_id=int(ls_project_id)).first()


def _resolve_platform_project_id(bound, ls_project):
    """LS 项目所属平台项目组 id：优先平台映射表；无映射时按 LS 项目 workspace 字段
    （LS 商业版口径：workspace 存平台项目组 id）。都无或指向不存在的项目组 → None。"""
    if bound is not None and bound.project_id is not None:
        return bound.project_id
    workspace = (ls_project or {}).get('workspace')
    if workspace in (None, ''):
        return None
    try:
        project_id = int(workspace)
    except (TypeError, ValueError):
        return None
    if db.session.query(Project.id).filter_by(id=project_id).first() is None:
        return None
    return project_id


def _assert_project_access(user, ls_project_id, client=None):
    """项目组权限校验：admin 直通；未绑定平台项目组或非成员 403。返回 (platform_project_id, bound)。

    无绑定但有 workspace 时把绑定落库（后续请求无需再查 LS）。
    """
    bound = _label_project_row(ls_project_id)
    if bound is not None and bound.project_id is not None:
        project_id = bound.project_id
    else:
        ls_project = (client or LabelStudioClient()).get_project(ls_project_id)
        if not isinstance(ls_project, dict):
            raise ManageError('Label Studio 项目 %s 查询响应异常' % ls_project_id, 502)
        workspace = ls_project.get('workspace')
        if workspace in (None, ''):
            raise ManageError('标注项目 %s 未绑定平台项目组' % ls_project_id, 403)
        try:
            project_id = int(workspace)
        except (TypeError, ValueError):
            raise ManageError('标注项目 %s 的 workspace 不是有效的平台项目组 id：%r' % (ls_project_id, workspace), 403)
        if db.session.query(Project.id).filter_by(id=project_id).first() is None:
            raise ManageError('标注项目 %s 的 workspace 指向的平台项目组 %s 不存在' % (ls_project_id, project_id), 403)
        if bound is None:
            bound = LabelProject(ls_project_id=int(ls_project_id), project_id=project_id,
                                 title=str(ls_project.get('title') or '')[:200], status=PROJECT_STATUS_ANNOTATING)
            db.session.add(bound)
        else:
            bound.project_id = project_id
        db.session.commit()
    if not user.is_admin() and project_id not in _member_project_ids(user):
        raise ManageError('非项目组成员，无权访问该标注项目', 403)
    return project_id, bound


def _fetch_all_ls_projects(client):
    items = []
    page = 1
    while True:
        if page > LIST_MAX_PAGES:
            raise ManageError('标注项目数量超过平台列表分页上限（%d 页）' % LIST_MAX_PAGES, 502)
        resp = client.list_projects(page=page, page_size=100)
        if isinstance(resp, list):
            items.extend(resp)
            break
        if not isinstance(resp, dict) or not isinstance(resp.get('results'), list):
            raise ManageError('Label Studio 标注项目列表响应异常', 502)
        items.extend(resp['results'])
        if not resp.get('next'):
            break
        page += 1
    return items


def _project_summary(item, bound, platform_project_id, user, member_groups):
    if not user.is_admin():
        if platform_project_id is None or platform_project_id not in member_groups:
            return None
    return {
        'id': item.get('id'),
        'title': item.get('title', ''),
        'description': item.get('description', ''),
        'is_published': item.get('is_published'),
        'state': item.get('state'),
        'task_number': item.get('task_number'),
        'finished_task_number': item.get('finished_task_number'),
        'platform_project_id': platform_project_id,
        'status': bound.status if bound is not None else '',
    }


def _assignment_dict(row):
    return {
        'id': row.id,
        'ls_project_id': row.ls_project_id,
        'ls_task_id': row.ls_task_id,
        'assignee_id': row.assignee_id,
        'status': row.status,
        'due_date': row.due_date.strftime('%Y-%m-%d %H:%M:%S') if row.due_date else '',
        'created_on': row.created_on.strftime('%Y-%m-%d %H:%M:%S') if row.created_on else '',
    }


def _quality_dict(row):
    return {
        'id': row.id,
        'ls_project_id': row.ls_project_id,
        'user_id': row.user_id,
        'username': row.user.username if row.user else '',
        'submitted_count': row.submitted_count,
        'approved_count': row.approved_count,
        'rejected_count': row.rejected_count,
        'avg_score': row.avg_score,
        'quality_score': row.quality_score,
        'last_calculated_on': row.last_calculated_on.strftime('%Y-%m-%d %H:%M:%S') if row.last_calculated_on else '',
    }


def _parse_due_date(value):
    if value in (None, ''):
        return None
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d'):
        try:
            return datetime.datetime.strptime(str(value), fmt)
        except ValueError:
            continue
    raise ManageError('due_date 格式非法（支持 YYYY-MM-DD 或 YYYY-MM-DD HH:MM:SS）: %r' % (value,), 400)


def _assert_assignee_member(assignee_id, project_id):
    assignee = db.session.query(MyUser).filter_by(id=assignee_id).first()
    if assignee is None:
        raise ManageError('指派用户 %s 不存在' % assignee_id, 400)
    if assignee.is_admin():
        return assignee
    member = db.session.query(Project_User.id).filter_by(project_id=project_id, user_id=assignee.id).first()
    if member is None:
        raise ManageError('用户 %s 不是平台项目组成员，不能分配标注任务' % assignee.username, 400)
    return assignee


def _latest_review(ls_project_id, task_id):
    return (db.session.query(LabelReview)
            .filter_by(ls_project_id=ls_project_id, ls_task_id=task_id)
            .order_by(LabelReview.id.desc()).first())


def _plan_assignment(ls_project_id, task_id, assignee_id, due_date):
    """返回 (existing_row_or_None, actions)；已有记录按状态/最近审核结论决定能否重新分配。"""
    row = db.session.query(LabelAssignment).filter_by(ls_project_id=ls_project_id, ls_task_id=task_id).first()
    if row is None:
        return None
    if row.status in ('assigned', 'in_progress'):
        raise ManageError('任务 %s 已分配给用户 %s（状态 %s），请先释放' % (task_id, row.assignee_id, row.status), 400)
    if row.status == 'submitted':
        raise ManageError('任务 %s 已提交待审核，不能重新分配' % task_id, 400)
    review = _latest_review(ls_project_id, task_id)
    if review is None or review.decision != 'rejected':
        raise ManageError('任务 %s 已审核通过，不能重新分配' % task_id, 400)
    return row


def _iter_ls_task_ids(client, ls_project_id):
    seen = set()
    page = 1
    while True:
        if page > LIST_MAX_PAGES:
            raise ManageError('标注项目任务数超过平台遍历上限，请改用 task_ids 指定任务分配', 400)
        resp = client.list_tasks(ls_project_id, page=page, page_size=TASK_FETCH_PAGE_SIZE)
        if isinstance(resp, list):
            items, has_next = resp, False
        elif isinstance(resp, dict) and isinstance(resp.get('results'), list):
            items, has_next = resp['results'], bool(resp.get('next'))
        else:
            raise ManageError('Label Studio 标注任务列表响应异常', 502)
        for item in items:
            if isinstance(item, dict) and item.get('id') is not None:
                task_id = int(item['id'])
                if task_id not in seen:
                    seen.add(task_id)
                    yield task_id
        if not has_next or not items:
            return
        page += 1


# ---------- webhook 事件处理 ----------


def _extract_webhook_project_id(payload):
    project = payload.get('project')
    if isinstance(project, dict) and project.get('id') is not None:
        return int(project['id'])
    annotation = payload.get('annotation')
    for item in (annotation if isinstance(annotation, list) else [annotation]):
        if isinstance(item, dict) and item.get('project') is not None:
            return int(item['project'])
    task = payload.get('task')
    if isinstance(task, dict) and task.get('project') is not None:
        return int(task['project'])
    return None


def _webhook_annotation_items(payload):
    annotation = payload.get('annotation')
    if annotation is None:
        return []
    return annotation if isinstance(annotation, list) else [annotation]


def _webhook_task_ids(payload):
    ids = []
    for item in payload.get('tasks') or []:
        if isinstance(item, dict) and item.get('id') is not None:
            ids.append(int(item['id']))
        elif isinstance(item, int):
            ids.append(item)
    return ids


def handle_webhook_event(payload):
    """处理 LS webhook 事件并更新平台侧项目状态/质量统计。

    未订阅动作或项目未绑定平台项目组属业务空操作（handled=False，HTTP 仍 200）。
    """
    action = payload.get('action')
    ls_project_id = _extract_webhook_project_id(payload)
    bound = _label_project_row(ls_project_id) if ls_project_id is not None else None
    if bound is None:
        return {'action': action, 'handled': False, 'ls_project_id': ls_project_id,
                'reason': '标注项目未绑定平台项目组'}
    now = datetime.datetime.now()
    project_payload = payload.get('project') if isinstance(payload.get('project'), dict) else {}

    if action == 'TASKS_CREATED':
        if project_payload.get('task_number') is not None:
            bound.task_number = int(project_payload['task_number'])
        else:
            bound.task_number = (bound.task_number or 0) + len(_webhook_task_ids(payload))
        if project_payload.get('finished_task_number') is not None:
            bound.finished_task_number = int(project_payload['finished_task_number'])
        bound.last_synced_on = now
        db.session.commit()
        return {'action': action, 'handled': True, 'ls_project_id': ls_project_id,
                'task_number': bound.task_number, 'finished_task_number': bound.finished_task_number}

    if action in ('ANNOTATION_CREATED', 'ANNOTATIONS_CREATED', 'ANNOTATION_UPDATED'):
        task_ids = set()
        for item in _webhook_annotation_items(payload):
            if isinstance(item, dict) and item.get('task') is not None:
                task_ids.add(int(item['task']))
        task_ids.update(_webhook_task_ids(payload))
        submitted = []
        for task_id in sorted(task_ids):
            row = (db.session.query(LabelAssignment)
                   .filter_by(ls_project_id=ls_project_id, ls_task_id=task_id).first())
            if row is not None and row.status != 'submitted':
                row.status = 'submitted'
                submitted.append(task_id)
        if submitted:
            recalculate_quality(ls_project_id)
        bound.last_synced_on = now
        db.session.commit()
        return {'action': action, 'handled': True, 'ls_project_id': ls_project_id, 'submitted_tasks': submitted}

    if action == 'PROJECT_UPDATED':
        if project_payload.get('title'):
            bound.title = str(project_payload['title'])[:200]
        if project_payload.get('task_number') is not None:
            bound.task_number = int(project_payload['task_number'])
        if project_payload.get('finished_task_number') is not None:
            bound.finished_task_number = int(project_payload['finished_task_number'])
        if project_payload.get('state') == 'COMPLETED':
            bound.status = PROJECT_STATUS_COMPLETED
        bound.last_synced_on = now
        db.session.commit()
        return {'action': action, 'handled': True, 'ls_project_id': ls_project_id,
                'title': bound.title, 'status': bound.status}

    if action == 'PROJECT_DELETED':
        for model in (LabelQuality, LabelReview, LabelAssignment):
            db.session.query(model).filter(model.ls_project_id == ls_project_id).delete()
        db.session.query(LabelProject).filter_by(id=bound.id).delete()
        db.session.commit()
        return {'action': action, 'handled': True, 'ls_project_id': ls_project_id, 'deleted': True}

    if action == 'TASKS_DELETED':
        task_ids = _webhook_task_ids(payload)
        removed = 0
        if task_ids:
            removed = (db.session.query(LabelAssignment)
                       .filter(LabelAssignment.ls_project_id == ls_project_id,
                               LabelAssignment.ls_task_id.in_(task_ids))
                       .delete(synchronize_session='fetch'))
            recalculate_quality(ls_project_id)
        bound.last_synced_on = now
        db.session.commit()
        return {'action': action, 'handled': True, 'ls_project_id': ls_project_id,
                'removed_tasks': removed, 'task_ids': task_ids}

    return {'action': action, 'handled': False, 'ls_project_id': ls_project_id, 'reason': '未订阅的 webhook 事件'}

