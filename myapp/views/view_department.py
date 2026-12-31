from flask_appbuilder.fieldwidgets import Select2Widget
from flask_babel import lazy_gettext as _
from wtforms import SelectField

from myapp import appbuilder, db
from myapp.exceptions import MyappException
from myapp.models.model_department import Department

from .baseApi import MyappModelRestApi
from .baseSQLA import MyappSQLAInterface as SQLAInterface

# R7 组织架构（L29-1 残留）：部门层级 CRUD + 成员归属（MyUser.department_id）。
# 校验：名称必填且唯一；上级部门不得为自身或下级部门（防环）；有下级部门或成员时拒绝删除。


def department_choices():
    """部门选项 [[id, path]...]，按 path 排序（表单下拉用）。"""
    departments = db.session.query(Department).all()
    return sorted([[dept.id, dept.path] for dept in departments], key=lambda item: item[1])


def _ancestors(department):
    node = department
    seen = set()
    while node is not None and node.id not in seen:
        seen.add(node.id)
        yield node
        node = node.parent


def validate_department(item, exclude_id=None):
    name = (item.name or '').strip()
    if not name:
        raise MyappException('部门名称不能为空')
    item.name = name
    query = db.session.query(Department).filter_by(name=name)
    if exclude_id is not None:
        query = query.filter(Department.id != exclude_id)
    if query.first():
        raise MyappException('部门名称已存在：%s' % name)
    if item.parent_id is not None and exclude_id is not None:
        parent = db.session.query(Department).get(item.parent_id)
        for ancestor in _ancestors(parent):
            if ancestor.id == exclude_id:
                raise MyappException('上级部门不能是自身或下级部门')


def validate_department_delete(department):
    if db.session.query(Department).filter_by(parent_id=department.id).first():
        raise MyappException('部门 %s 存在下级部门，请先删除或迁移下级部门' % department.name)
    if department.member_count:
        raise MyappException('部门 %s 仍有 %d 名成员，请先调整成员归属' % (department.name, department.member_count))


class Department_ModelView(MyappModelRestApi):
    route_base = '/department_modelview/api'
    label_title = _('组织架构')
    datamodel = SQLAInterface(Department)

    base_permissions = ['can_add', 'can_show', 'can_edit', 'can_list', 'can_delete']
    base_order = ('id', 'desc')
    order_columns = ['id']
    list_columns = ['name', 'path', 'parent', 'member_count', 'describe']
    show_columns = ['id', 'name', 'parent', 'path', 'member_count', 'describe', 'created_on']
    add_columns = ['name', 'parent_id', 'describe']
    edit_columns = add_columns
    search_columns = ['name']
    label_columns = {
        'name': _('部门名称'),
        'parent_id': _('上级部门'),
        'parent': _('上级部门'),
        'path': _('部门路径'),
        'member_count': _('成员数'),
        'describe': _('描述'),
        'created_on': _('创建时间'),
    }
    description_columns = {
        'parent_id': _('上级部门；留空=顶级部门（不得为自身或下级部门）'),
    }

    def pre_add_web(self, department=None):
        self.add_form_extra_fields['parent_id'] = SelectField(
            _('上级部门'), widget=Select2Widget(),
            choices=[['', '顶级部门']] + department_choices())

    pre_update_web = pre_add_web

    def pre_add_req(self, req_json, *args, **kwargs):
        if isinstance(req_json, dict) and str(req_json.get('parent_id', '')).strip() == '':
            req_json['parent_id'] = None
        return req_json

    pre_update_req = pre_add_req

    def pre_add(self, item):
        validate_department(item)

    def pre_update(self, item):
        validate_department(item, exclude_id=item.id)

    def pre_delete(self, item):
        validate_department_delete(item)


appbuilder.add_api(Department_ModelView)
