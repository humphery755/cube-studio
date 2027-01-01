"""数据集 SDK：压缩/解压、Fernet 加解密、上传/下载（网络层 mock）。"""
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from cryptography.fernet import Fernet, InvalidToken

from cubestudio.dataset.dataset import Dataset
from cubestudio.request import model_client
from cubestudio.request.model_client import ApiError


class _Resp:
    def __init__(self, status_code=200, payload=None, content=b'', text=''):
        self.status_code = status_code
        self._payload = payload
        self.content = content
        self.text = text
        self.headers = {}

    def json(self):
        if self._payload is None:
            raise ValueError('not json')
        return self._payload


class DatasetOpsTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='cubestudio_dataset_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        model_client.HOST = 'http://host:8080'
        model_client.TOKEN = 'tok'

    def test_compress_and_decompress_round_trip(self):
        data_dir = os.path.join(self.tmp, 'coco')
        os.makedirs(os.path.join(data_dir, 'images'))
        with open(os.path.join(data_dir, 'images', 'a.txt'), 'w') as f:
            f.write('hello')
        dataset = Dataset({'id': 1, 'name': 'coco'})
        zip_path = os.path.join(self.tmp, 'coco.zip')
        dataset.compress(zip_path, data_dir)
        self.assertTrue(os.path.isfile(zip_path))
        out_dir = os.path.join(self.tmp, 'out')
        dataset.decompress(zip_path, out_dir)
        self.assertTrue(os.path.isfile(os.path.join(out_dir, 'coco', 'images', 'a.txt')))

    def test_decompress_rejects_zip_slip(self):
        zip_path = os.path.join(self.tmp, 'evil.zip')
        with zipfile.ZipFile(zip_path, 'w') as zf:
            zf.writestr('../evil.txt', 'x')
        with self.assertRaises(ValueError):
            Dataset({'id': 1}).decompress(zip_path, os.path.join(self.tmp, 'safe'))

    def test_encrypt_decrypt_with_fernet(self):
        src = os.path.join(self.tmp, 'raw.bin')
        with open(src, 'wb') as f:
            f.write(b'secret-data')
        key = Fernet.generate_key()
        dataset = Dataset({'id': 1})
        enc = os.path.join(self.tmp, 'raw.bin.crypt')
        dec = os.path.join(self.tmp, 'raw.out')
        dataset.encrypt(src, enc, key)
        self.assertNotEqual(open(enc, 'rb').read(), b'secret-data')
        dataset.decrypt(enc, dec, key)
        self.assertEqual(open(dec, 'rb').read(), b'secret-data')

    def test_decrypt_with_wrong_key_raises(self):
        src = os.path.join(self.tmp, 'raw.bin')
        with open(src, 'wb') as f:
            f.write(b'secret-data')
        enc = os.path.join(self.tmp, 'raw.bin.crypt')
        Dataset({'id': 1}).encrypt(src, enc, Fernet.generate_key())
        with self.assertRaises(InvalidToken):
            Dataset({'id': 1}).decrypt(enc, os.path.join(self.tmp, 'out'), Fernet.generate_key())

    def test_encrypt_requires_key(self):
        with self.assertRaises(ValueError):
            Dataset({'id': 1}).encrypt('/etc/hostname', os.path.join(self.tmp, 'x'), '')

    def test_upload_registers_path_and_partition(self):
        src = os.path.join(self.tmp, 'coco.zip')
        with open(src, 'wb') as f:
            f.write(b'zipdata')
        dataset = Dataset({'id': 1, 'name': 'coco', 'path': '', 'segment': ''}, client=mock.Mock())
        dataset.client.upload.return_value = {'status': 0, 'result': {'path': '/mnt/u/dataset-upload/x_coco.zip'}}
        dataset.client.update.side_effect = lambda pk, **kw: Dataset(
            dict(dataset._data, id=pk, **kw), client=dataset.client)
        dataset.upload(src)
        self.assertEqual(dataset.path, '/mnt/u/dataset-upload/x_coco.zip')
        self.assertEqual(dataset.client.upload.call_args[0][0], '/upload_file/')

        dataset2 = Dataset({'id': 2, 'name': 'coco', 'segment': '{}'}, client=mock.Mock())
        dataset2.client.upload.return_value = {'status': 0, 'result': {'path': '/mnt/u/p1.zip'}}
        dataset2.client.update.side_effect = lambda pk, **kw: Dataset(
            dict(dataset2._data, id=pk, **kw), client=dataset2.client)
        dataset2.upload([src], partition='20230201')
        self.assertEqual(json.loads(dataset2.segment), {'20230201': ['/mnt/u/p1.zip']})

    def test_upload_missing_file_raises(self):
        dataset = Dataset({'id': 1}, client=mock.Mock())
        with self.assertRaises(FileNotFoundError):
            dataset.upload(os.path.join(self.tmp, 'no.zip'))

    def test_download_partition_files(self):
        dataset = Dataset({'id': 5, 'name': 'coco'}, client=mock.Mock())
        dataset.client._call.return_value = {
            'status': 0, 'result': {'download_urls': ['http://host:8080/static/mnt/u/p1.zip']}}
        with mock.patch('cubestudio.dataset.dataset.requests.get',
                        return_value=_Resp(content=b'filedata')) as get:
            files = dataset.download(partition='20230201', des_dir=os.path.join(self.tmp, 'dl'))
        self.assertEqual(dataset.client._call.call_args[0], ('GET', '/download/5/20230201'))
        self.assertEqual(len(files), 1)
        self.assertEqual(os.path.basename(files[0]), 'p1.zip')
        self.assertEqual(open(files[0], 'rb').read(), b'filedata')
        self.assertEqual(get.call_args[1]['headers']['Authorization'], 'tok')

    def test_download_http_error_raises(self):
        dataset = Dataset({'id': 5, 'name': 'coco'}, client=mock.Mock())
        dataset.client._call.return_value = {
            'status': 0, 'result': {'download_urls': ['http://host/x.zip']}}
        with mock.patch('cubestudio.dataset.dataset.requests.get', return_value=_Resp(status_code=404)):
            with self.assertRaises(ApiError):
                dataset.download(des_dir=self.tmp)


if __name__ == '__main__':
    unittest.main()
