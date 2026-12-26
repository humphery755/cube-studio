# G1-1 RBAC 激活（灰度）：双向回归矩阵——非 admin 各角色 × 核心接口「已授权放行 + 未授权 403」；
# admin 全过；开关关时全员放行（现状逐字节一致）。
import sys
import os
import uuid
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service
ensure_mysql_service()

from unittest import mock
from flask import g
from myapp import app, db, conf, security_manager


# 核心接口 viewmenu（class_permission_name，取自真实 PermissionView 行）
VM_TASK = 'Task_ModelView_Api'            # 业务视图
VM_NOTEBOOK = 'Notebook_ModelView_Api'    # 业务视图
VM_ORG = 'Project_ModelView_org_Api'      # 业务视图
VM_PROJ_USER = 'Project_User_ModelView_Api'  # 业务视图（creator 自助管理）
VM_USER = 'User_ModelView_Api'            # admin 域（用户管理）
VM_LOG = 'LOG_ModelView_Api'              # admin 域（日志）


class RbacRegression(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # 幂等：先建全量 permissionview 行，再绑定 Gamma/Public 初始授权矩阵（seed 幂等）
        with app.app_context():
            security_manager.seed_rbac_matrices()
            db.session.commit()

    def setUp(self):
        self._unames = []

    def tearDown(self):
        from myapp.security import MyUser
        with app.app_context():
            for uname in self._unames:
                row = db.session.query(MyUser).filter_by(username=uname).first()
                if row:
                    db.session.delete(row)
            db.session.commit()

    def _mk_user(self, role_name):
        name = '%s_rbt_%s' % (role_name.lower(), uuid.uuid4().hex[:6])
        with app.app_context():
            role = security_manager.find_role(role_name)
            u = security_manager.add_org_user(
                name, name, '', '', '%s@test.com' % name, [role], password='', hashed_password='Abcd1234'
            )
        self._unames.append(name)
        return name

    @staticmethod
    def _on():
        return mock.patch.dict(conf, {'ENABLE_RBAC': True})

    @staticmethod
    def _off():
        return mock.patch.dict(conf, {'ENABLE_RBAC': False})

    def _access(self, username, perm, view):
        from myapp.security import MyUser
        with app.app_context():
            with app.test_request_context():
                g.user = db.session.query(MyUser).filter_by(username=username).first()
                return security_manager.has_access(perm, view)

    def _can_access(self, username, perm, view):
        from myapp.security import MyUser
        with app.app_context():
            with app.test_request_context():
                g.user = db.session.query(MyUser).filter_by(username=username).first()
                return security_manager.can_access(perm, view)

    def test_gamma_authorized_list_passes_and_denied_admin_403(self):
        """Gamma：业务视图 list 放行；admin 域 delete 走未授权 403（双向）。"""
        u = self._mk_user('Gamma')
        with self._on():
            self.assertTrue(self._access(u, 'can_list', VM_TASK))        # 已授权放行
            self.assertTrue(self._access(u, 'can_show', VM_NOTEBOOK))
            self.assertFalse(self._access(u, 'can_delete', VM_USER))     # 未授权 403
            self.assertFalse(self._can_access(u, 'can_delete', VM_LOG))

    def test_gamma_can_manage_project_members(self):
        """Gamma：项目组成员管理是业务域（creator 自助），add 放行。"""
        u = self._mk_user('Gamma')
        with self._on():
            self.assertTrue(self._access(u, 'can_add', VM_PROJ_USER))
            self.assertTrue(self._access(u, 'can_edit', VM_TASK))

    def test_public_readonly_list_passes_add_403(self):
        """Public 只读：list/show 放行；add 未授权 403（双向）。"""
        u = self._mk_user('Public')
        with self._on():
            self.assertTrue(self._access(u, 'can_show', VM_NOTEBOOK))
            self.assertTrue(self._access(u, 'can_list', VM_ORG))
            self.assertFalse(self._access(u, 'can_add', VM_TASK))
            self.assertFalse(self._access(u, 'can_edit', VM_NOTEBOOK))
            self.assertFalse(self._access(u, 'can_delete', VM_USER))

    def test_admin_bypasses_everything(self):
        """admin 恒过：含 admin 域视图的 delete。"""
        u = self._mk_user('Admin')
        with self._on():
            self.assertTrue(self._access(u, 'can_list', VM_USER))
            self.assertTrue(self._access(u, 'can_delete', VM_USER))
            self.assertTrue(self._access(u, 'can_add', VM_TASK))

    def test_switch_off_allows_everyone(self):
        """开关关 = 现状：登录恒放行（回归路径逐字节一致）。"""
        gamma = self._mk_user('Gamma')
        public = self._mk_user('Public')
        with self._off():
            # can_access 走 g.user（登录态恒放行）
            self.assertTrue(self._can_access(gamma, 'can_delete', VM_USER))
            self.assertTrue(self._can_access(public, 'can_add', VM_TASK))
            # has_access 走 flask-login current_user，打桩已认证
            with mock.patch('myapp.security.current_user') as cu:
                cu.is_authenticated = True
                self.assertTrue(security_manager.has_access('can_delete', VM_USER))

    def test_rbac_allows_gate_when_off(self):
        """baseApi._rbac_allows：开关关恒放行（即使 view 能力声明不含该权限）；开启时按能力声明+矩阵拒/放。"""
        from myapp.security import MyUser
        from myapp.views.baseApi import MyappModelRestApi

        def fake_view(perms, cls_name=VM_TASK):
            return mock.Mock(
                base_permissions=perms,
                class_permission_name=cls_name,
                appbuilder=mock.Mock(sm=security_manager),
            )

        # 开关关：能力声明缺 can_delete 也放行（现状）
        with self._off():
            self.assertTrue(MyappModelRestApi._rbac_allows(fake_view(['can_list']), 'can_delete'))

        gamma_u = self._mk_user('Gamma')
        with self._on():
            with app.app_context(), app.test_request_context():
                g.user = db.session.query(MyUser).filter_by(username=gamma_u).first()
                # 能力声明含 can_list + Gamma 有授权 → 放行
                self.assertTrue(MyappModelRestApi._rbac_allows(fake_view(['can_list', 'can_add']), 'can_list'))
                # 能力声明含 can_delete 但 viewmenu 是 admin 域且 Gamma 无授权 → 拒绝
                self.assertFalse(MyappModelRestApi._rbac_allows(fake_view(['can_list', 'can_delete'], VM_USER), 'can_delete'))
                # 能力声明不含该权限 → 拒绝（无论矩阵）
                self.assertFalse(MyappModelRestApi._rbac_allows(fake_view(['can_list']), 'can_add'))


class RbacSeedBasics(unittest.TestCase):
    """种子矩阵：Public 无写权限、Gamma 有业务写权限、admin 域保持仅 admin。"""

    def test_public_has_no_write_grants(self):
        with app.app_context():
            import json
            public = security_manager.find_role('Public')
            write_perms = {'can_add', 'can_edit', 'can_delete'}
            writes = [pv for pv in public.permissions if pv.permission.name in write_perms]
            self.assertEqual(writes, [])
            # 与 Gamma 相比：Public 是所有 list/show 的只读角色
            self.assertGreater(len(public.permissions), 0)

    def test_admin_domain_not_granted_to_public(self):
        with app.app_context():
            public = security_manager.find_role('Public')
            admin_views = {VM_USER, VM_LOG}
            granted_admin = [pv for pv in public.permissions if pv.view_menu.name in admin_views]
            self.assertEqual(granted_admin, [])

    def test_seed_is_idempotent(self):
        with app.app_context():
            before = len(security_manager.find_role('Gamma').permissions)
            security_manager.seed_rbac_matrices()
            after = len(security_manager.find_role('Gamma').permissions)
            self.assertEqual(before, after)   # 再次执行不重复追加


if __name__ == '__main__':
    unittest.main()