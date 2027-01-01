"""CubeStudio 平台 REST 薄客户端（requests）。

init(host, username, token) 校验 token 与用户名匹配，并预实例化内置 Client：
Images / Project / Pipeline / Repository / Workflow / Task / Job_Template / MyUser / User /
Notebook / InferenceService / Status?（TrainModel）。

服务端列表接口用 `form_data`（JSON）承载 FAB 过滤条件：
    GET <host><path>/?form_data={"filters":[{"col":"name","opr":"eq","value":"x"}],"page":0,"page_size":100}
响应形如 {"status":0,"message":"success","result":{"data":[...],"count":n}}。
"""
import json
import os

import requests

from cubestudio.request.model import Model

DEFAULT_TIMEOUT = (10, 300)

class ApiError(RuntimeError):
    """平台接口返回错误（HTTP >= 400 或业务 status != 0）"""

    def __init__(self, message, status_code=None, payload=None):
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


# 全局连接信息（init 设置）
HOST = ''
USERNAME = ''
TOKEN = ''


def _headers():
    return {'Authorization': TOKEN, 'Content-Type': 'application/json'}


def request_raw(method, path, params=None, json_body=None, files=None,
                allow_redirects=True, timeout=DEFAULT_TIMEOUT):
    """直接请求平台（path 形如 /task_modelview/api/run/1），返回 requests.Response。"""
    if not HOST:
        raise ApiError('尚未初始化 SDK：请先调用 init(host, username, token)')
    url = HOST + path
    headers = {'Authorization': TOKEN}
    if files is None:
        headers['Content-Type'] = 'application/json'
    return requests.request(method, url, params=params, json=json_body, files=files,
                            headers=headers, timeout=timeout, allow_redirects=allow_redirects,
                            verify=False)


def parse_response(response):
    """统一解析平台响应：HTTP 错误 / 非 JSON / 业务 status != 0 显式抛 ApiError。"""
    try:
        body = response.json()
    except ValueError:
        raise ApiError('平台返回非 JSON 响应（HTTP %s）: %s' % (
            response.status_code, str(response.text)[:200]), response.status_code)
    if response.status_code >= 400:
        message = body.get('message') if isinstance(body, dict) else str(body)
        raise ApiError(message or str(body), response.status_code, body)
    if isinstance(body, dict) and body.get('status') not in (0, None):
        raise ApiError(body.get('message') or '平台接口返回失败', response.status_code, body)
    return body


class Model_Client:
    """对某类平台资源（Model.path）做通用 CRUD 与动作调用。"""

    def __init__(self, model_class):
        self.model_class = model_class
        self.path = model_class.path

    def _call(self, method, suffix='', params=None, json_body=None, files=None,
              allow_redirects=True):
        response = request_raw(method, self.path + suffix, params=params, json_body=json_body,
                               files=files, allow_redirects=allow_redirects)
        return parse_response(response)

    def _action(self, suffix, method='GET', json_body=None):
        """调用可能 302 跳转或返回非 JSON 的动作端点：3xx 视为受理成功。"""
        response = request_raw(method, self.path + suffix, json_body=json_body, allow_redirects=False)
        if response.status_code >= 400:
            raise ApiError('平台接口返回 HTTP %s' % response.status_code, response.status_code)
        if 300 <= response.status_code < 400:
            return {'status': 0, 'redirect': response.headers.get('Location', '')}
        try:
            body = response.json()
        except ValueError:
            return {'status': 0, 'text': str(response.text)[:500]}
        if isinstance(body, dict) and body.get('status') not in (0, None):
            raise ApiError(body.get('message') or '平台接口返回失败', response.status_code, body)
        return body

    def _serialize(self, kwargs):
        payload = {}
        for key, value in kwargs.items():
            if isinstance(value, Model):
                payload[key] = value.id
            elif isinstance(value, (list, tuple)):
                payload[key] = [item.id if isinstance(item, Model) else item for item in value]
            else:
                payload[key] = value
        return payload

    def _filters(self, filters):
        return [{'col': col, 'opr': 'eq', 'value': value}
                for col, value in self._serialize(filters).items() if value is not None]

    def _to_model(self, data):
        return self.model_class(data or {}, client=self)

    def search(self, page_size=100, **filters):
        items = []
        page = 0
        while True:
            form_data = {'filters': self._filters(filters), 'page': page, 'page_size': page_size}
            body = self._call('GET', '/', params={'form_data': json.dumps(form_data, default=str)})
            result = body.get('result') or {}
            data = result.get('data') or []
            items.extend(self._to_model(item) for item in data)
            count = result.get('count', len(items))
            page += 1
            if len(data) < page_size or len(items) >= count:
                break
        return items

    def list(self, **filters):
        return self.search(**filters)

    def one(self, **filters):
        items = self.search(page_size=1, **filters)
        return items[0] if items else None

    def show(self, pk):
        body = self._call('GET', '/%s' % pk)
        result = body.get('result')
        return self._to_model(result if isinstance(result, dict) else {})

    def add(self, **kwargs):
        body = self._call('POST', '/', json_body=self._serialize(kwargs))
        return self._to_model(body.get('result') or {})

    def update(self, pk, **kwargs):
        body = self._call('PUT', '/%s' % pk, json_body=self._serialize(kwargs))
        result = body.get('result')
        if not isinstance(result, dict):
            result = dict(kwargs, id=pk)
        return self._to_model(result)

    def delete(self, pk):
        return self._call('DELETE', '/%s' % pk)

    def add_or_update(self, **kwargs):
        lookup = {key: kwargs[key] for key in self.model_class.identity if key in kwargs}
        existing = self.one(**lookup) if lookup else None
        if existing is not None:
            return self.update(existing.id, **kwargs)
        return self.add(**kwargs)

    def single_action(self, name, pk):
        return self._action('/action/%s/%s' % (name, pk))

    def multi_action(self, name, ids):
        return self._action('/multi_action/%s' % name, method='POST', json_body={'ids': list(ids)})

    def upload(self, suffix, file_path):
        """multipart 上传文件到平台端点。"""
        with open(file_path, 'rb') as f:
            response = request_raw('POST', self.path + suffix,
                                   files={'file': (os.path.basename(file_path), f)})
        return parse_response(response)


def get_host():
    return HOST


def _builtin_client_classes():
    from cubestudio.train.task import (
        Images, InferenceService, Job_Template, MyUser, Notebook, Pipeline, Project,
        Repository, Task, TrainModel, User, Workflow,
    )
    return {
        'Images': Images, 'Project': Project, 'Pipeline': Pipeline, 'Repository': Repository,
        'Workflow': Workflow, 'Task': Task, 'Job_Template': Job_Template, 'MyUser': MyUser,
        'User': User, 'Notebook': Notebook, 'InferenceService': InferenceService,
        'TrainModel': TrainModel,
    }


def init(host, username, token):
    """初始化全局连接：用 /users/api/ 校验 token 与 username 匹配，并预实例化内置 Client。"""
    global HOST, USERNAME, TOKEN
    host = str(host or '').strip().rstrip('/')
    username = str(username or '').strip()
    token = str(token or '').strip()
    if not host or not username or not token:
        raise ValueError('init 需要 host/username/token')
    HOST, USERNAME, TOKEN = host, username, token
    users = Model_Client(_builtin_client_classes()['MyUser']).search(username=username)
    if not any(getattr(user, 'username', None) == username for user in users):
        raise ValueError('token和用户名不匹配')
    for name, model_class in _builtin_client_classes().items():
        globals()[name] = Model_Client(model_class)
    print('初始化验证成功')
    return True


def Client(model_class):
    """取某资源类的通用客户端。"""
    return Model_Client(model_class)

