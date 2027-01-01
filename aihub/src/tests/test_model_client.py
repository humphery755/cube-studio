"""SDK 薄客户端：Model / Model_Client CRUD + 动作 + init(token 校验)。请求层全部 mock。"""
import json
import os
import sys
import unittest
from unittest import mock

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from cubestudio.request import model_client
from cubestudio.request.model import Model
from cubestudio.request.model_client import ApiError, Client, Model_Client, init


class _Resp:
    def __init__(self, status_code=200, payload=None, text=''):
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self.headers = {}

    def json(self):
        if self._payload is None:
            raise ValueError('not json')
        return self._payload


class _Item(Model):
    path = '/item_modelview/api'
    identity = ('name',)


class _Parent(Model):
    path = '/parent_modelview/api'
    identity = ('name',)


class _Child(Model):
    path = '/child_modelview/api'
    identity = ('parent', 'name')


def _list_body(items, count=None):
    return {'status': 0, 'message': 'success',
            'result': {'data': items, 'count': len(items) if count is None else count}}


class InitTest(unittest.TestCase):

    def setUp(self):
        self._orig = (model_client.HOST, model_client.USERNAME, model_client.TOKEN)
        self.addCleanup(self._restore)

    def _restore(self):
        model_client.HOST, model_client.USERNAME, model_client.TOKEN = self._orig

    def test_init_validates_token_via_users_api(self):
        calls = []

        def fake_request(method, url, **kwargs):
            calls.append((method, url, kwargs))
            return _Resp(payload=_list_body([{'id': 1, 'username': 'admin'}]))

        with mock.patch.object(model_client.requests, 'request', side_effect=fake_request):
            ok = init(host='http://host:8080/', username='admin', token='tok')
        self.assertTrue(ok)
        self.assertEqual(model_client.HOST, 'http://host:8080')
        self.assertEqual(model_client.USERNAME, 'admin')
        self.assertEqual(model_client.TOKEN, 'tok')
        method, url, kwargs = calls[0]
        self.assertEqual(method, 'GET')
        self.assertEqual(url, 'http://host:8080/users/api/')
        self.assertEqual(kwargs['headers']['Authorization'], 'tok')
        self.assertIn('admin', kwargs['params']['form_data'])
        # 预实例化内置 Client
        self.assertIsInstance(model_client.Project, Model_Client)
        self.assertIsInstance(model_client.InferenceService, Model_Client)
        self.assertIsInstance(model_client.Notebook, Model_Client)

    def test_init_rejects_mismatched_user(self):
        with mock.patch.object(model_client.requests, 'request',
                               return_value=_Resp(payload=_list_body([{'id': 1, 'username': 'other'}]))):
            with self.assertRaises(ValueError) as ctx:
                init(host='http://host', username='admin', token='tok')
        self.assertIn('token和用户名不匹配', str(ctx.exception))

    def test_init_requires_all_args(self):
        for args in (('', 'u', 't'), ('h', '', 't'), ('h', 'u', '')):
            with self.assertRaises(ValueError):
                init(*args)


class CrudTest(unittest.TestCase):

    def setUp(self):
        model_client.HOST = 'http://host:8080'
        model_client.TOKEN = 'tok'
        model_client.USERNAME = 'admin'

    def test_one_builds_form_data_filters(self):
        with mock.patch.object(model_client.requests, 'request',
                               return_value=_Resp(payload=_list_body([{'id': 3, 'name': 'public'}]))) as req:
            item = Client(_Item).one(name='public')
        self.assertEqual(item.id, 3)
        self.assertEqual(item.name, 'public')
        self.assertIsInstance(item, _Item)
        method, url = req.call_args[0][0], req.call_args[0][1]
        self.assertEqual(method, 'GET')
        self.assertEqual(url, 'http://host:8080/item_modelview/api/')
        form_data = json.loads(req.call_args[1]['params']['form_data'])
        self.assertEqual(form_data['filters'], [{'col': 'name', 'opr': 'eq', 'value': 'public'}])
        self.assertEqual(form_data['page_size'], 1)

    def test_one_returns_none_when_not_found(self):
        with mock.patch.object(model_client.requests, 'request', return_value=_Resp(payload=_list_body([]))):
            self.assertIsNone(Client(_Item).one(name='missing'))

    def test_list_paginates_until_count_reached(self):
        page0 = _list_body([{'id': i, 'name': 'n%d' % i} for i in range(2)], count=3)
        page1 = _list_body([{'id': 2, 'name': 'n2'}], count=3)
        with mock.patch.object(model_client.requests, 'request', side_effect=[_Resp(payload=page0), _Resp(payload=page1)]) as req:
            items = Client(_Item).list(page_size=2)
        self.assertEqual(len(items), 3)
        self.assertEqual(req.call_count, 2)
        pages = [json.loads(c[1]['params']['form_data'])['page'] for c in req.call_args_list]
        self.assertEqual(pages, [0, 1])

    def test_add_serializes_model_references(self):
        seen = {}

        def fake_request(method, url, **kwargs):
            seen.update(method=method, url=url, json=kwargs.get('json'))
            return _Resp(payload={'status': 0, 'result': {'id': 5, 'name': 'child1'}})

        parent = _Parent({'id': 9, 'name': 'p'})
        with mock.patch.object(model_client.requests, 'request', side_effect=fake_request):
            child = Client(_Child).add(name='child1', parent=parent)
        self.assertEqual(seen['method'], 'POST')
        self.assertEqual(seen['url'], 'http://host:8080/child_modelview/api/')
        self.assertEqual(seen['json'], {'name': 'child1', 'parent': 9})
        self.assertEqual(child.id, 5)

    def test_update_puts_partial_body(self):
        with mock.patch.object(model_client.requests, 'request',
                               return_value=_Resp(payload={'status': 0, 'result': {'id': 5, 'name': 'new'}})) as req:
            item = Client(_Item).update(5, name='new')
        self.assertEqual(req.call_args[0][0], 'PUT')
        self.assertEqual(req.call_args[0][1], 'http://host:8080/item_modelview/api/5')
        self.assertEqual(req.call_args[1]['json'], {'name': 'new'})
        self.assertEqual(item.name, 'new')

    def test_add_or_update_uses_identity(self):
        existing = _Resp(payload=_list_body([{'id': 7, 'name': 'x'}]))
        updated = _Resp(payload={'status': 0, 'result': {'id': 7, 'name': 'x', 'describe': 'd'}})
        with mock.patch.object(model_client.requests, 'request', side_effect=[existing, updated]) as req:
            item = Client(_Item).add_or_update(name='x', describe='d')
        self.assertEqual(item.id, 7)
        self.assertEqual(req.call_args_list[1][0][0], 'PUT')

    def test_add_or_update_creates_when_absent(self):
        empty = _Resp(payload=_list_body([]))
        created = _Resp(payload={'status': 0, 'result': {'id': 8, 'name': 'y'}})
        with mock.patch.object(model_client.requests, 'request', side_effect=[empty, created]) as req:
            item = Client(_Item).add_or_update(name='y')
        self.assertEqual(item.id, 8)
        self.assertEqual(req.call_args_list[1][0][0], 'POST')

    def test_child_identity_includes_parent(self):
        with mock.patch.object(model_client.requests, 'request',
                               return_value=_Resp(payload=_list_body([]))) as req:
            Client(_Child).one(parent=_Parent({'id': 4}), name='c')
        form_data = json.loads(req.call_args[1]['params']['form_data'])
        self.assertEqual(form_data['filters'], [
            {'col': 'parent', 'opr': 'eq', 'value': 4},
            {'col': 'name', 'opr': 'eq', 'value': 'c'},
        ])

    def test_delete_and_actions(self):
        with mock.patch.object(model_client.requests, 'request',
                               return_value=_Resp(payload={'status': 0, 'message': 'success'})) as req:
            Client(_Item).delete(3)
            self.assertEqual(req.call_args[0][0], 'DELETE')
            self.assertEqual(req.call_args[0][1], 'http://host:8080/item_modelview/api/3')
            Client(_Item).single_action('save_store', 3)
            self.assertEqual(req.call_args[0][1], 'http://host:8080/item_modelview/api/action/save_store/3')
            Client(_Item).multi_action('muldelete', [1, 2])
            self.assertEqual(req.call_args[0][1], 'http://host:8080/item_modelview/api/multi_action/muldelete')
            self.assertEqual(req.call_args[1]['json'], {'ids': [1, 2]})

    def test_http_error_raises_api_error(self):
        with mock.patch.object(model_client.requests, 'request',
                               return_value=_Resp(status_code=403, payload={'message': 'no permission'})):
            with self.assertRaises(ApiError) as ctx:
                Client(_Item).show(1)
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertIn('no permission', str(ctx.exception))

    def test_business_status_error_raises_api_error(self):
        with mock.patch.object(model_client.requests, 'request',
                               return_value=_Resp(payload={'status': 1, 'message': '失败原因'})):
            with self.assertRaises(ApiError) as ctx:
                Client(_Item).add(name='z')
        self.assertIn('失败原因', str(ctx.exception))

    def test_instance_update_and_to_dict(self):
        item = _Item({'id': 1, 'name': 'a', 'created_on': '2027-01-01'}, client=Client(_Item))
        with mock.patch.object(model_client.requests, 'request',
                               return_value=_Resp(payload={'status': 0, 'result': {'id': 1, 'name': 'b'}})):
            item.update(name='b')
        self.assertEqual(item.name, 'b')
        self.assertEqual(item.to_dict()['id'], 1)


if __name__ == '__main__':
    unittest.main()
