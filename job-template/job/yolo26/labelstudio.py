# -*- coding: utf-8 -*-
"""Label Studio ML Backend 辅助：图片下载与 setup 状态保存。

供 yolo26 server.py 的 /labelstudio/{predict,setup,health} 端点使用。
"""
import os
import time

import requests


class LabelStudio_ML_Backend:
    """保存 Label Studio 回传的访问参数，并按需下载图片到本地。"""

    def __init__(self):
        self.access_token = None
        self.hostname = None
        self.project = None

    def health(self, **kwargs):
        return {}

    def setup(self, **kwargs):
        missing = [key for key in ('access_token', 'hostname', 'project') if key not in kwargs]
        if missing:
            raise ValueError('labelstudio setup 缺少字段: %s' % ','.join(missing))
        self.access_token = kwargs['access_token']
        self.hostname = kwargs['hostname']
        self.project = kwargs['project']
        return {}

    def download_image(self, image_path, save_dir='result'):
        """下载/定位待推理图片；HTTP 非 200 显式报错。返回本地图片路径。"""
        if not image_path:
            raise ValueError('image_path 为空')
        if not (image_path.startswith('http://') or image_path.startswith('https://')):
            if not os.path.exists(image_path):
                raise FileNotFoundError('本地图片不存在: %s' % image_path)
            return image_path

        url = image_path
        if self.hostname and self.hostname in url and '/labelstudio/data/upload' in url:
            url = url.replace('/labelstudio/data/upload', '/labelstudio/media/upload')
        ext = os.path.splitext(url.split('?')[0])[1] or '.jpg'
        os.makedirs(save_dir, exist_ok=True)
        save_path = os.path.join(save_dir, 'result%d%s' % (int(time.time() * 1000), ext))
        headers = {'Authorization': 'Token %s' % self.access_token} if self.access_token else {}
        response = requests.get(url, headers=headers, timeout=30)
        if response.status_code != 200:
            raise RuntimeError('下载图片失败（%s）: HTTP %d' % (url, response.status_code))
        with open(save_path, 'wb') as f:
            f.write(response.content)
        return save_path
