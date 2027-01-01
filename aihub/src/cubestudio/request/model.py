"""平台 REST 资源对象的通用基类：字段映射到属性，to_dict/update/delete 走薄客户端。"""
import json


class Model:
    """平台 REST 记录的对象表示。

    子类声明：
    - path：服务端 route_base（如 /project_modelview/api）
    - identity：add_or_update 用来定位已有记录的字段元组（如 ('name',)）
    """
    path = ''
    identity = ('name',)

    def __init__(self, data=None, client=None):
        self._client = client
        self._data = {}
        if data:
            self._update_data(data)

    def _update_data(self, data):
        self._data.update(data)
        for key, value in data.items():
            setattr(self, key, value)

    def to_dict(self):
        return json.loads(json.dumps(self._data, default=str))

    @property
    def client(self):
        if self._client is None:
            from cubestudio.request.model_client import Model_Client
            self._client = Model_Client(self.__class__)
        return self._client

    def update(self, **kwargs):
        updated = self.client.update(self.id, **kwargs)
        self._update_data(updated._data)
        return self

    def delete(self):
        return self.client.delete(self.id)

    def __repr__(self):
        return '<%s %s>' % (self.__class__.__name__, self._data.get('name', self._data.get('id', '')))
