"""数据集 SDK：压缩(zip) / Fernet 加解密 / 上传（平台上传接口落个人工作目录） / 下载。"""
import json
import os
import urllib.parse
import zipfile

import requests
from cryptography.fernet import Fernet

from cubestudio.request import model_client
from cubestudio.request.model import Model
from cubestudio.request.model_client import ApiError


class Dataset(Model):
    path = '/dataset_modelview/api'
    identity = ('name', 'version')

    def compress(self, zip_path, compress_dir):
        """把 compress_dir 目录打包为 zip（zip 内保留顶层目录名，与上游文档一致）。"""
        compress_dir = os.path.normpath(compress_dir)
        if not os.path.isdir(compress_dir):
            raise FileNotFoundError('待压缩目录不存在: %s' % compress_dir)
        parent = os.path.dirname(os.path.abspath(compress_dir))
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for root, _dirs, files in os.walk(compress_dir):
                for filename in files:
                    full_path = os.path.join(root, filename)
                    zf.write(full_path, os.path.relpath(full_path, parent))
        return zip_path

    def decompress(self, zip_path, extract_dir=None):
        """解压 zip 到 extract_dir（默认当前目录），逐项校验防 zip slip 路径穿越。"""
        if not os.path.isfile(zip_path):
            raise FileNotFoundError('待解压文件不存在: %s' % zip_path)
        target = os.path.abspath(extract_dir or os.getcwd())
        os.makedirs(target, exist_ok=True)
        with zipfile.ZipFile(zip_path) as zf:
            for member in zf.namelist():
                dest = os.path.realpath(os.path.join(target, member))
                if dest != os.path.realpath(target) and not dest.startswith(os.path.realpath(target) + os.sep):
                    raise ValueError('压缩包包含越界路径: %s' % member)
            zf.extractall(target)
        return target

    @staticmethod
    def _fernet(key):
        if not key:
            raise ValueError('缺少加解密密钥（Fernet key）')
        key_bytes = key if isinstance(key, bytes) else str(key).encode('utf-8')
        return Fernet(key_bytes)

    def encrypt(self, file_path, save_path, key):
        """用 Fernet 对称密钥加密文件（cryptography 成熟实现）。"""
        if not os.path.isfile(file_path):
            raise FileNotFoundError('待加密文件不存在: %s' % file_path)
        fernet = self._fernet(key)
        with open(file_path, 'rb') as f:
            data = f.read()
        with open(save_path, 'wb') as f:
            f.write(fernet.encrypt(data))
        return save_path

    def decrypt(self, file_path, save_path, key):
        """用同一 Fernet 密钥解密文件（密钥不匹配时 cryptography.InvalidToken 上抛）。"""
        if not os.path.isfile(file_path):
            raise FileNotFoundError('待解密文件不存在: %s' % file_path)
        fernet = self._fernet(key)
        with open(file_path, 'rb') as f:
            data = f.read()
        with open(save_path, 'wb') as f:
            f.write(fernet.decrypt(data))
        return save_path

    def upload(self, file_path_list, partition=''):
        """上传文件到平台个人工作目录并登记到数据集 path 或 segment[partition]。"""
        if isinstance(file_path_list, str):
            file_path_list = [file_path_list]
        paths = []
        for file_path in file_path_list:
            if not os.path.isfile(file_path):
                raise FileNotFoundError('待上传文件不存在: %s' % file_path)
            body = self.client.upload('/upload_file/', file_path)
            uploaded = (body.get('result') or {}).get('path', '')
            if not uploaded:
                raise ApiError('上传接口未返回文件路径: %s' % file_path)
            paths.append(uploaded)
        if partition:
            try:
                segment = json.loads(self.segment) if self.segment else {}
            except (TypeError, ValueError):
                segment = {}
            segment[str(partition)] = paths
            self.update(segment=json.dumps(segment, ensure_ascii=False))
        else:
            existing = [item for item in str(self.path or '').split('\n') if item.strip()]
            self.update(path='\n'.join(existing + paths))
        return paths

    def download(self, partition='', des_dir=None):
        """按数据集（或指定分区）下载文件到本地目录（默认当前目录），返回本地文件列表。"""
        suffix = '/download/%s' % self.id
        if partition:
            suffix += '/' + urllib.parse.quote(str(partition))
        body = self.client._call('GET', suffix)
        urls = (body.get('result') or {}).get('download_urls') or []
        if not urls:
            raise ApiError('数据集 %s 没有可下载的文件地址' % self.name)
        target = os.path.abspath(des_dir or os.getcwd())
        os.makedirs(target, exist_ok=True)
        local_files = []
        for url in urls:
            filename = os.path.basename(urllib.parse.urlparse(url).path) or 'dataset.bin'
            local_path = os.path.join(target, filename)
            response = requests.get(url, headers={'Authorization': model_client.TOKEN},
                                    timeout=model_client.DEFAULT_TIMEOUT, verify=False)
            if response.status_code != 200:
                raise ApiError('下载 %s 失败：HTTP %s' % (url, response.status_code), response.status_code)
            with open(local_path, 'wb') as f:
                f.write(response.content)
            local_files.append(local_path)
        return local_files
