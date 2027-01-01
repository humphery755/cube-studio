"""Label Studio API 客户端测试（WP-K）：端点路径、鉴权头、请求载荷与显式错误语义。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_label_studio_client.py'
"""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

import requests

from myapp.utils import label_studio_client as ls

BASE = 'http://ls.local:8080'
TOKEN = 'tok-123'


def _resp(status=200, payload=None, content=None, text=None):
    resp = mock.Mock()
    resp.status_code = status
    if content is None:
        content = b'' if payload is None else json.dumps(payload).encode('utf-8')
    resp.content = content
    resp.json.return_value = payload
    resp.text = text if text is not None else content.decode('utf-8', 'replace')
    return resp


def _make_client():
    with mock.patch.object(ls, 'conf', {'LABEL_STUDIO_HOST': BASE, 'LABEL_STUDIO_API_TOKEN': TOKEN}):
        return ls.LabelStudioClient()


class ClientConfigTest(unittest.TestCase):
    def _client(self, conf):
        with mock.patch.object(ls, 'conf', conf):
            return ls.LabelStudioClient()

    def test_missing_host_raises(self):
        with self.assertRaises(ls.LabelStudioConfigError):
            self._client({'LABEL_STUDIO_API_TOKEN': TOKEN})

    def test_missing_token_raises(self):
        with self.assertRaises(ls.LabelStudioConfigError):
            self._client({'LABEL_STUDIO_HOST': BASE})

    def test_blank_token_raises(self):
        with self.assertRaises(ls.LabelStudioConfigError):
            self._client({'LABEL_STUDIO_HOST': BASE, 'LABEL_STUDIO_API_TOKEN': '   '})

    def test_base_url_trailing_slash_trimmed(self):
        client = self._client({'LABEL_STUDIO_HOST': BASE + '/', 'LABEL_STUDIO_API_TOKEN': TOKEN})
        self.assertEqual(client.base_url, BASE)


class RequestContractTest(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def test_auth_header_and_timeout(self):
        with mock.patch.object(ls.requests, 'get', return_value=_resp(payload={'id': 1})) as get:
            self.assertEqual(self.client.get_project(1), {'id': 1})
        args, kwargs = get.call_args
        self.assertEqual(args[0], BASE + '/api/projects/1/')
        self.assertEqual(kwargs['headers'], {'Authorization': 'Token ' + TOKEN})
        self.assertEqual(kwargs['timeout'], ls.DEFAULT_TIMEOUT)

    def test_no_content_returns_empty_dict(self):
        with mock.patch.object(ls.requests, 'delete', return_value=_resp(status=204)):
            self.assertEqual(self.client.delete_project(1), {})

    def test_connection_error_raises_unavailable(self):
        with mock.patch.object(ls.requests, 'get', side_effect=requests.ConnectionError('refused')):
            with self.assertRaises(ls.LabelStudioUnavailableError):
                self.client.get_project(1)

    def test_timeout_raises_unavailable(self):
        with mock.patch.object(ls.requests, 'get', side_effect=requests.Timeout('slow')):
            with self.assertRaises(ls.LabelStudioUnavailableError):
                self.client.get_project(1)

    def test_non_2xx_raises_api_error_with_status(self):
        with mock.patch.object(ls.requests, 'get', return_value=_resp(status=404, content=b'{"detail":"Not found."}')):
            with self.assertRaises(ls.LabelStudioAPIError) as ctx:
                self.client.get_project(1)
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertIn('404', str(ctx.exception))

    def test_non_json_response_raises_api_error(self):
        resp = _resp(status=200, content=b'<html>login</html>')
        resp.json.side_effect = ValueError('not json')
        with mock.patch.object(ls.requests, 'get', return_value=resp):
            with self.assertRaises(ls.LabelStudioAPIError):
                self.client.get_project(1)


class ProjectApiTest(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def test_list_projects(self):
        payload = {'count': 1, 'results': [{'id': 1}]}
        with mock.patch.object(ls.requests, 'get', return_value=_resp(payload=payload)) as get:
            self.assertEqual(self.client.list_projects(page=2, page_size=50), payload)
        args, kwargs = get.call_args
        self.assertEqual(args[0], BASE + '/api/projects/')
        self.assertEqual(kwargs['params'], {'page': 2, 'page_size': 50})

    def test_create_project_payload(self):
        with mock.patch.object(ls.requests, 'post', return_value=_resp(status=201, payload={'id': 7})) as post:
            self.assertEqual(self.client.create_project('标题', description='描述'), {'id': 7})
        args, kwargs = post.call_args
        self.assertEqual(args[0], BASE + '/api/projects/')
        self.assertEqual(kwargs['json'], {'title': '标题', 'description': '描述', 'label_config': '<View></View>'})

    def test_create_project_requires_title(self):
        with mock.patch.object(ls.requests, 'post') as post:
            with self.assertRaises(ValueError):
                self.client.create_project('')
        post.assert_not_called()

    def test_update_project(self):
        with mock.patch.object(ls.requests, 'patch', return_value=_resp(payload={'id': 7, 'title': '新'})) as patch:
            self.client.update_project(7, title='新')
        args, kwargs = patch.call_args
        self.assertEqual(args[0], BASE + '/api/projects/7/')
        self.assertEqual(kwargs['json'], {'title': '新'})

    def test_update_project_without_fields_raises(self):
        with mock.patch.object(ls.requests, 'patch') as patch:
            with self.assertRaises(ValueError):
                self.client.update_project(7)
        patch.assert_not_called()

    def test_set_project_status_annotating_publishes(self):
        with mock.patch.object(ls.requests, 'patch', return_value=_resp(payload={'id': 7})) as patch:
            self.client.set_project_status(7, ls.STATUS_ANNOTATING)
        self.assertEqual(patch.call_args[1]['json'], {'is_published': True})

    def test_set_project_status_paused_unpublishes(self):
        with mock.patch.object(ls.requests, 'patch', return_value=_resp(payload={'id': 7})) as patch:
            self.client.set_project_status(7, ls.STATUS_PAUSED)
        self.assertEqual(patch.call_args[1]['json'], {'is_published': False})

    def test_set_project_status_completed_unpublishes(self):
        with mock.patch.object(ls.requests, 'patch', return_value=_resp(payload={'id': 7})) as patch:
            self.client.set_project_status(7, ls.STATUS_COMPLETED)
        self.assertEqual(patch.call_args[1]['json'], {'is_published': False})

    def test_set_project_status_unknown_raises(self):
        with mock.patch.object(ls.requests, 'patch') as patch:
            with self.assertRaises(ValueError):
                self.client.set_project_status(7, 'archived')
        patch.assert_not_called()


class TaskApiTest(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def test_import_tasks_requests_task_ids(self):
        tasks = [{'data': {'text': 'a'}}]
        with mock.patch.object(ls.requests, 'post', return_value=_resp(status=201, payload={'task_count': 1, 'task_ids': [11]})) as post:
            self.assertEqual(self.client.import_tasks(3, tasks), {'task_count': 1, 'task_ids': [11]})
        args, kwargs = post.call_args
        self.assertEqual(args[0], BASE + '/api/projects/3/import')
        self.assertEqual(kwargs['params'], {'return_task_ids': 'true'})
        self.assertEqual(kwargs['json'], tasks)

    def test_import_tasks_rejects_non_list(self):
        with mock.patch.object(ls.requests, 'post') as post:
            with self.assertRaises(ValueError):
                self.client.import_tasks(3, {'data': {}})
            with self.assertRaises(ValueError):
                self.client.import_tasks(3, [])
        post.assert_not_called()

    def test_import_tasks_queued_response_raises(self):
        # 异步导入（返回 {"import": id}）拿不到 task_ids：显式报错，不当成功
        with mock.patch.object(ls.requests, 'post', return_value=_resp(status=201, payload={'import': 5})):
            with self.assertRaises(ls.LabelStudioAPIError):
                self.client.import_tasks(3, [{'data': {}}])

    def test_list_tasks(self):
        payload = {'count': 2, 'results': [{'id': 11}, {'id': 12}]}
        with mock.patch.object(ls.requests, 'get', return_value=_resp(payload=payload)) as get:
            self.assertEqual(self.client.list_tasks(3, page=1, page_size=100), payload)
        args, kwargs = get.call_args
        self.assertEqual(args[0], BASE + '/api/tasks/')
        self.assertEqual(kwargs['params'], {'project': 3, 'page': 1, 'page_size': 100})

    def test_get_task(self):
        with mock.patch.object(ls.requests, 'get', return_value=_resp(payload={'id': 11, 'project': 3})) as get:
            self.assertEqual(self.client.get_task(11), {'id': 11, 'project': 3})
        self.assertEqual(get.call_args[0][0], BASE + '/api/tasks/11/')

    def test_task_agreement(self):
        with mock.patch.object(ls.requests, 'get', return_value=_resp(payload={'total_annotations': 2})) as get:
            self.assertEqual(self.client.task_agreement(11), {'total_annotations': 2})
        self.assertEqual(get.call_args[0][0], BASE + '/api/tasks/11/agreement/')

    def test_task_summary(self):
        with mock.patch.object(ls.requests, 'get', return_value=_resp(payload={'total_annotations': 2})) as get:
            self.assertEqual(self.client.task_summary(11), {'total_annotations': 2})
        self.assertEqual(get.call_args[0][0], BASE + '/api/tasks/11/summary/')


class AnnotationApiTest(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def test_list_annotations(self):
        with mock.patch.object(ls.requests, 'get', return_value=_resp(payload=[{'id': 90}])) as get:
            self.assertEqual(self.client.list_annotations(11), [{'id': 90}])
        self.assertEqual(get.call_args[0][0], BASE + '/api/tasks/11/annotations/')

    def test_get_annotation(self):
        with mock.patch.object(ls.requests, 'get', return_value=_resp(payload={'id': 90, 'task': 11})) as get:
            self.assertEqual(self.client.get_annotation(90), {'id': 90, 'task': 11})
        self.assertEqual(get.call_args[0][0], BASE + '/api/annotations/90/')

    def test_create_annotation(self):
        result = [{'from_name': 'c', 'to_name': 't', 'type': 'choices', 'value': {'choices': ['正面']}}]
        with mock.patch.object(ls.requests, 'post', return_value=_resp(status=201, payload={'id': 90})) as post:
            self.assertEqual(self.client.create_annotation(11, result, completed_by=5), {'id': 90})
        args, kwargs = post.call_args
        self.assertEqual(args[0], BASE + '/api/tasks/11/annotations/')
        self.assertEqual(kwargs['json'], {'result': result, 'was_cancelled': False, 'completed_by': 5})

    def test_review_annotation_approved_sends_reviewed_and_accepted(self):
        with mock.patch.object(ls.requests, 'patch', return_value=_resp(payload={'id': 90, 'reviewed': True})) as patch:
            self.assertEqual(self.client.review_annotation(90, True), {'id': 90, 'reviewed': True})
        args, kwargs = patch.call_args
        self.assertEqual(args[0], BASE + '/api/annotations/90/')
        self.assertEqual(kwargs['json'], {'reviewed': True, 'last_action': 'accepted'})

    def test_review_annotation_rejected_sends_reviewed_and_rejected(self):
        with mock.patch.object(ls.requests, 'patch', return_value=_resp(payload={'id': 90, 'reviewed': False})) as patch:
            self.client.review_annotation(90, False)
        self.assertEqual(patch.call_args[1]['json'], {'reviewed': False, 'last_action': 'rejected'})

    def test_review_annotation_accepts_last_action_echo(self):
        # 部署的 LS fork 无 reviewed 字段，原生 last_action 回显即视为写入生效
        with mock.patch.object(ls.requests, 'patch', return_value=_resp(payload={'id': 90, 'last_action': 'accepted'})):
            self.assertEqual(self.client.review_annotation(90, True)['last_action'], 'accepted')

    def test_review_annotation_without_echo_raises(self):
        # LS 静默忽略未知字段：响应未回显任何审核字段必须报错，不得当成功
        with mock.patch.object(ls.requests, 'patch', return_value=_resp(payload={'id': 90, 'result': []})):
            with self.assertRaises(ls.LabelStudioAPIError):
                self.client.review_annotation(90, True)

    def test_review_annotation_reviewed_mismatch_raises(self):
        with mock.patch.object(ls.requests, 'patch', return_value=_resp(payload={'id': 90, 'reviewed': False})):
            with self.assertRaises(ls.LabelStudioAPIError):
                self.client.review_annotation(90, True)


class MemberApiTest(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def test_list_org_members(self):
        with mock.patch.object(ls.requests, 'get', return_value=_resp(payload=[{'user': 1}])) as get:
            self.assertEqual(self.client.list_org_members(1), [{'user': 1}])
        self.assertEqual(get.call_args[0][0], BASE + '/api/iam/organizations/1/members/')

    def test_add_org_member_by_user_id(self):
        with mock.patch.object(ls.requests, 'post', return_value=_resp(status=201, payload={'user': 2})) as post:
            self.client.add_org_member(1, role='admin', user_id=2)
        args, kwargs = post.call_args
        self.assertEqual(args[0], BASE + '/api/iam/organizations/1/members/')
        self.assertEqual(kwargs['json'], {'role': 'admin', 'user_id': 2})

    def test_add_org_member_by_email(self):
        with mock.patch.object(ls.requests, 'post', return_value=_resp(status=201, payload={'user': 2})) as post:
            self.client.add_org_member(1, email='a@example.com')
        self.assertEqual(post.call_args[1]['json'], {'role': 'annotator', 'email': 'a@example.com'})

    def test_add_org_member_without_identity_raises(self):
        with mock.patch.object(ls.requests, 'post') as post:
            with self.assertRaises(ValueError):
                self.client.add_org_member(1)
        post.assert_not_called()

    def test_add_org_member_invalid_role_raises(self):
        with mock.patch.object(ls.requests, 'post') as post:
            with self.assertRaises(ValueError):
                self.client.add_org_member(1, role='reviewer', user_id=2)
        post.assert_not_called()

    def test_set_org_member_role(self):
        with mock.patch.object(ls.requests, 'patch', return_value=_resp(payload={'user': 2, 'role': 'admin'})) as patch:
            self.client.set_org_member_role(1, 2, 'admin')
        args, kwargs = patch.call_args
        self.assertEqual(args[0], BASE + '/api/iam/organizations/1/members/2/role/')
        self.assertEqual(kwargs['json'], {'role': 'admin'})

    def test_set_org_member_role_invalid_raises(self):
        with mock.patch.object(ls.requests, 'patch') as patch:
            with self.assertRaises(ValueError):
                self.client.set_org_member_role(1, 2, 'owner')
        patch.assert_not_called()

    def test_list_project_members(self):
        with mock.patch.object(ls.requests, 'get', return_value=_resp(payload=[{'id': 3}])) as get:
            self.assertEqual(self.client.list_project_members(7), [{'id': 3}])
        self.assertEqual(get.call_args[0][0], BASE + '/api/projects/7/iam/members/')

    def test_add_project_member(self):
        with mock.patch.object(ls.requests, 'post', return_value=_resp(status=201, payload={'id': 3})) as post:
            self.client.add_project_member(7, 2)
        args, kwargs = post.call_args
        self.assertEqual(args[0], BASE + '/api/projects/7/iam/members/')
        self.assertEqual(kwargs['json'], {'user_id': 2})

    def test_remove_project_member(self):
        with mock.patch.object(ls.requests, 'delete', return_value=_resp(status=204)) as delete:
            self.assertEqual(self.client.remove_project_member(7, 3), {})
        self.assertEqual(delete.call_args[0][0], BASE + '/api/projects/7/iam/members/3/')


class WebhookApiTest(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def test_list_webhooks_by_project(self):
        with mock.patch.object(ls.requests, 'get', return_value=_resp(payload=[{'id': 1}])) as get:
            self.client.list_webhooks(project_id=7)
        args, kwargs = get.call_args
        self.assertEqual(args[0], BASE + '/api/webhooks/')
        self.assertEqual(kwargs['params'], {'project': 7})

    def test_create_webhook_payload(self):
        with mock.patch.object(ls.requests, 'post', return_value=_resp(status=201, payload={'id': 1})) as post:
            self.client.create_webhook('http://platform/labelstudio_modelview/api/webhook?token=t', project_id=7,
                                       actions=['TASKS_CREATED', 'ANNOTATION_CREATED'])
        args, kwargs = post.call_args
        self.assertEqual(args[0], BASE + '/api/webhooks/')
        self.assertEqual(kwargs['json'], {
            'url': 'http://platform/labelstudio_modelview/api/webhook?token=t',
            'send_payload': True,
            'send_for_all_actions': False,
            'headers': {},
            'is_active': True,
            'project': 7,
            'actions': ['TASKS_CREATED', 'ANNOTATION_CREATED'],
        })

    def test_create_webhook_requires_url(self):
        with mock.patch.object(ls.requests, 'post') as post:
            with self.assertRaises(ValueError):
                self.client.create_webhook('', project_id=7)
        post.assert_not_called()

    def test_update_webhook(self):
        with mock.patch.object(ls.requests, 'patch', return_value=_resp(payload={'id': 1})) as patch:
            self.client.update_webhook(1, is_active=False)
        self.assertEqual(patch.call_args[0][0], BASE + '/api/webhooks/1/')
        self.assertEqual(patch.call_args[1]['json'], {'is_active': False})

    def test_delete_webhook(self):
        with mock.patch.object(ls.requests, 'delete', return_value=_resp(status=204)) as delete:
            self.assertEqual(self.client.delete_webhook(1), {})
        self.assertEqual(delete.call_args[0][0], BASE + '/api/webhooks/1/')

    def test_webhook_actions(self):
        with mock.patch.object(ls.requests, 'get', return_value=_resp(payload={'TASKS_CREATED': {}})) as get:
            self.assertEqual(self.client.webhook_actions(), {'TASKS_CREATED': {}})
        self.assertEqual(get.call_args[0][0], BASE + '/api/webhooks/info/')


class StorageApiTest(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def test_list_import_storages(self):
        with mock.patch.object(ls.requests, 'get', return_value=_resp(payload=[{'id': 1}])) as get:
            self.client.list_storages(7)
        args, kwargs = get.call_args
        self.assertEqual(args[0], BASE + '/api/storages/')
        self.assertEqual(kwargs['params'], {'project': 7})

    def test_list_export_storages(self):
        with mock.patch.object(ls.requests, 'get', return_value=_resp(payload=[{'id': 2}])) as get:
            self.client.list_storages(7, export=True)
        self.assertEqual(get.call_args[0][0], BASE + '/api/storages/export')
        self.assertEqual(get.call_args[1]['params'], {'project': 7})

    def test_create_import_storage(self):
        payload = {'project': 7, 'title': 'src', 'path': '/mnt/admin/images'}
        with mock.patch.object(ls.requests, 'post', return_value=_resp(status=201, payload={'id': 1})) as post:
            self.client.create_storage('localfiles', payload)
        self.assertEqual(post.call_args[0][0], BASE + '/api/storages/localfiles/')
        self.assertEqual(post.call_args[1]['json'], payload)

    def test_create_export_storage(self):
        payload = {'project': 7, 'title': 'dst', 'path': '/mnt/admin/result'}
        with mock.patch.object(ls.requests, 'post', return_value=_resp(status=201, payload={'id': 2})) as post:
            self.client.create_storage('localfiles', payload, export=True)
        self.assertEqual(post.call_args[0][0], BASE + '/api/storages/export/localfiles')

    def test_sync_import_storage(self):
        with mock.patch.object(ls.requests, 'post', return_value=_resp(payload={'id': 1, 'status': 'completed'})) as post:
            self.client.sync_storage('localfiles', 1)
        self.assertEqual(post.call_args[0][0], BASE + '/api/storages/localfiles/1/sync')

    def test_sync_export_storage(self):
        with mock.patch.object(ls.requests, 'post', return_value=_resp(payload={'id': 2})) as post:
            self.client.sync_storage('localfiles', 2, export=True)
        self.assertEqual(post.call_args[0][0], BASE + '/api/storages/export/localfiles/2/sync')

    def test_delete_storage(self):
        with mock.patch.object(ls.requests, 'delete', return_value=_resp(status=204)) as delete:
            self.client.delete_storage('localfiles', 1)
        self.assertEqual(delete.call_args[0][0], BASE + '/api/storages/localfiles/1')

    def test_illegal_storage_type_raises(self):
        for storage_type in ('', 's3/../x', 'S3', '../etc', None):
            with mock.patch.object(ls.requests, 'post') as post:
                with self.assertRaises(ValueError):
                    self.client.create_storage(storage_type, {'project': 7})
            post.assert_not_called()


class ExportApiTest(unittest.TestCase):
    def setUp(self):
        self.client = _make_client()

    def test_export_project_returns_raw_content(self):
        with mock.patch.object(ls.requests, 'get', return_value=_resp(content=b'[{"id": 11}]')) as get:
            self.assertEqual(self.client.export_project(7), b'[{"id": 11}]')
        args, kwargs = get.call_args
        self.assertEqual(args[0], BASE + '/api/projects/7/export')
        self.assertEqual(kwargs['params'], {'exportType': 'JSON', 'download_all_tasks': 'true'})

    def test_export_project_only_annotated(self):
        with mock.patch.object(ls.requests, 'get', return_value=_resp(content=b'[]')) as get:
            self.client.export_project(7, export_type='CSV', download_all_tasks=False)
        self.assertEqual(get.call_args[1]['params'], {'exportType': 'CSV', 'download_all_tasks': 'false'})


if __name__ == '__main__':
    unittest.main()
