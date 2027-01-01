# Authentik 组同步客户端（环境受限档）：项目组→Authentik 组幂等对齐、失败上抛。
import sys
import os
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service
ensure_mysql_service()

from myapp import conf


def _resp(status_code=200, json_data=None):
    r = mock.Mock()
    r.status_code = status_code
    r.json.return_value = json_data or {}
    return r


class SyncGroupTest(unittest.TestCase):
    """authentik_sync 客户端行为契约（mock requests，不触真实网络）。"""

    def setUp(self):
        import myapp.utils.authentik_sync as mod
        self.mod = mod

    def _client(self):
        return self.mod.AuthentikClient('http://authentik.test', 'fake-token')

    def test_create_group_when_absent(self):
        client = self._client()
        with mock.patch.object(client, '_request') as req:
            req.side_effect = [_resp(200, {'results': []}),   # attributes 过滤空
                               _resp(200, {'results': []}),   # name 过滤空
                               _resp(201, {'pk': 1, 'name': 'cube-演示项目'}),  # POST 建组
                               _resp(200, {'users': [], 'users_obj': []}),  # GET 详情
                               _resp(200, {'results': []}),   # GET users 查 a 无
                               _resp(201, {'pk': 4, 'email': 'a@example.com'}),   # POST users 建 a
                               _resp(200, {'results': [{'pk': 4, 'email': 'a@example.com'}]}),  # 再查 a
                               _resp(204, {}),                # add_user
                               ]
            client.sync_group(11, '演示项目', ['a@example.com'])
        post_call = req.call_args_list[2]
        self.assertEqual(post_call.args[0], 'POST')
        self.assertIn('groups/', post_call.args[1])
        self.assertEqual(post_call.kwargs['json']['name'], 'cube-演示项目')
        self.assertEqual(post_call.kwargs['json']['attributes'], {'cube_project_id': 11})

    def test_attributes_filter_uses_json_param_form(self):
        # Authentik 2024.x GroupFilter：?attributes={"cube_project_id": N}（非 __ 双下划线形态）
        client = self._client()
        with mock.patch.object(client, '_request') as req:
            req.side_effect = [_resp(200, {'results': []}), _resp(200, {'results': []}),
                               _resp(201, {'pk': 1}), _resp(200, {'users': [], 'users_obj': []})]
            client.sync_group(11, '项目', [])
        params = req.call_args_list[0].kwargs.get('params') or {}
        self.assertIn('attributes', params)
        import json as _json
        self.assertEqual(_json.loads(params['attributes']), {'cube_project_id': 11})

    def test_rename_patches_by_attributes_anchor(self):
        # 改名场景：attributes 锚定命中旧组 → 按 pk PATCH 新名，不重建
        client = self._client()
        with mock.patch.object(client, '_request') as req:
            req.side_effect = [
                _resp(200, {'results': [
                    {'pk': 7, 'name': 'cube-旧名', 'attributes': {'cube_project_id': 7}}]}),
                _resp(200, {'pk': 7}),                                       # PATCH
                _resp(200, {'users': [], 'users_obj': []}),                  # GET 详情
            ]
            client.sync_group(7, '新名', [])
        self.assertEqual(req.call_args_list[1].args[0], 'PATCH')
        self.assertIn('/groups/7/', req.call_args_list[1].args[1])
        self.assertEqual(req.call_args_list[1].kwargs['json']['name'], 'cube-新名')

    def test_non_matching_attr_row_falls_back_to_name_lookup(self):
        # attributes 过滤返回行但 attributes.cube_project_id 不匹配 → 拒绝该行，按 name 兜底
        client = self._client()
        with mock.patch.object(client, '_request') as req:
            req.side_effect = [
                _resp(200, {'results': [
                    {'pk': 99, 'name': 'authentik Admins', 'attributes': {}}]}),  # 不匹配行
                _resp(200, {'results': [{'pk': 7, 'name': 'cube-项目'}]}),         # name 命中
                _resp(200, {'pk': 7}),                                             # 补 anchor PATCH
                _resp(200, {'users': [], 'users_obj': []}),
            ]
            client.sync_group(7, '项目', [])
        # 第二个调用应为 GET name 过滤（非 PATCH 99 号组）
        name_params = req.call_args_list[1].kwargs.get('params') or {}
        self.assertEqual(name_params.get('name'), 'cube-项目')

    def test_members_added_and_removed_aligned(self):
        client = self._client()
        with mock.patch.object(client, '_request') as req:
            req.side_effect = [
                _resp(200, {'results': [
                    {'pk': 7, 'name': 'cube-项目', 'attributes': {'cube_project_id': 7}}]}),
                _resp(200, {'users': [2, 3], 'users_obj': [
                    {'pk': 2, 'email': 'b@example.com'}, {'pk': 3, 'email': 'c@example.com'}]}),
                _resp(200, {'results': []}),                                # 查 a 无
                _resp(201, {'pk': 4, 'email': 'a@example.com'}),              # 建 a
                _resp(200, {'results': [{'pk': 4, 'email': 'a@example.com'}]}),  # 再查 a
                _resp(204, {}),   # add_user a
                _resp(200, {'results': [{'pk': 3, 'email': 'c@example.com'}]}),  # 查 c
                _resp(204, {}),   # remove_user c
            ]
            client.sync_group(7, '项目', ['a@example.com', 'b@example.com'])
        urls = [c.args[1] for c in req.call_args_list]
        self.assertTrue(any('add_user' in u for u in urls), '应调用 add_user')
        self.assertTrue(any('remove_user' in u for u in urls), '应调用 remove_user')

    def test_member_user_created_when_missing(self):
        client = self._client()
        with mock.patch.object(client, '_request') as req:
            req.side_effect = [
                _resp(200, {'results': [
                    {'pk': 7, 'name': 'cube-项目', 'attributes': {'cube_project_id': 7}}]}),
                _resp(200, {'users': [], 'users_obj': []}),
                _resp(200, {'results': []}),
                _resp(201, {'pk': 9, 'email': 'a@example.com'}),
                _resp(200, {'results': [{'pk': 9, 'email': 'a@example.com'}]}),
                _resp(204, {}),
            ]
            client.sync_group(7, '项目', ['a@example.com'])
        create_user = [c for c in req.call_args_list
                       if c.args[1].endswith('/users/') and c.args[0] == 'POST']
        self.assertTrue(create_user, '缺用户时应先建 user')

    def test_http_error_raises_with_project_name(self):
        client = self._client()
        with mock.patch.object(self.mod.requests, 'request', return_value=_resp(500, {'detail': 'boom'})):
            with self.assertRaises(RuntimeError) as ctx:
                client.sync_group(1, '演示项目', [])
        self.assertIn('演示项目', str(ctx.exception))

    def test_delete_group_idempotent(self):
        client = self._client()
        with mock.patch.object(client, '_request') as req:
            req.return_value = _resp(200, {'results': []})
            client.delete_group('不存在组')  # 查无 → 不 DELETE 不抛
        self.assertTrue(all(c.args[0] != 'DELETE' for c in req.call_args_list))
        with mock.patch.object(client, '_request') as req:
            req.side_effect = [_resp(200, {'results': [{'pk': 5, 'name': 'cube-x'}]}),
                               _resp(204, {})]
            client.delete_group('x')
        self.assertEqual(req.call_args_list[1].args[0], 'DELETE')

    def test_missing_config_raises(self):
        # conf 启动时缓存 env——须 patch conf 而非 os.environ（真实 env 已配置时仍可测）
        from myapp import conf
        with mock.patch.dict(conf, {'AUTHENTIK_BASE_URL': '', 'AUTHENTIK_API_TOKEN': ''}):
            with self.assertRaises(RuntimeError):
                self.mod.sync_all_groups()

    def test_sync_all_groups_walks_projects(self):
        with mock.patch.object(self.mod, 'get_client') as gc:
            fake = mock.Mock()
            fake.sync_group = mock.Mock()
            gc.return_value = fake
            with mock.patch.object(self.mod, '_list_org_projects',
                                   return_value=[(11, '项目A', ['a@example.com']),
                                                 (12, '项目B', ['b@example.com'])]):
                self.mod.sync_all_groups()
        self.assertEqual(fake.sync_group.call_count, 2)
        self.assertEqual(fake.sync_group.call_args_list[0].args, (11, '项目A', ['a@example.com']))


if __name__ == '__main__':
    unittest.main()
