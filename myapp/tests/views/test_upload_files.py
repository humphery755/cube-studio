import io
import os
import sys
import tempfile
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp.views.baseApi import save_upload_to_target
from myapp.utils.dataset_files import DatasetFileError, DatasetFileTooLarge


def _file(name='a.csv', content=b'1,2,3\n'):
    from types import SimpleNamespace
    return SimpleNamespace(filename=name, stream=io.BytesIO(content))


class TestUploadFiles(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, 'mnt', 'user1'), exist_ok=True)
        os.makedirs(os.path.join(self.root, 'mnt', 'other'), exist_ok=True)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    def test_valid_upload_lands_and_returns_virtual_path(self):
        virtual, local, size = save_upload_to_target(
            _file(), '/mnt/user1/assets', 'user1', False, self.root, 10 * 1024 * 1024)
        self.assertTrue(virtual.startswith('/mnt/user1/assets/'))
        self.assertTrue(virtual.endswith('a.csv'))
        self.assertTrue(os.path.exists(local))
        self.assertEqual(size, 6)

    def test_default_target_dir(self):
        virtual, local, _ = save_upload_to_target(
            _file(), '', 'user1', False, self.root, 10 * 1024 * 1024)
        self.assertTrue(virtual.startswith('/mnt/user1/upload/a.csv'))

    def test_disallowed_suffix_rejected(self):
        with self.assertRaises(DatasetFileError):
            save_upload_to_target(_file('x.html'), '/mnt/user1/a', 'user1', False, self.root, 1)

    def test_path_traversal_rejected(self):
        with self.assertRaises(DatasetFileError):
            save_upload_to_target(_file('x.csv'), '/mnt/user1/../../etc', 'user1', False, self.root, 1)

    def test_non_admin_cannot_write_other_area(self):
        with self.assertRaises(DatasetFileError):
            save_upload_to_target(_file('x.csv'), '/mnt/other/assets', 'user1', False, self.root, 1)

    def test_non_admin_dotdot_into_sibling_rejected(self):
        # 越权检查基于 realpath 真实落盘路径：`/mnt/user1/../../mnt/other` 规范化落在 sibling，
        # 字符串前缀('/mnt/user1/')无法防 `..`——必须按规范化后落点判定越权拒绝
        os.makedirs(os.path.join(self.root, 'mnt', 'other', 'assets'), exist_ok=True)
        with self.assertRaises(DatasetFileError):
            save_upload_to_target(
                _file('x.csv'), '/mnt/user1/../../mnt/other/assets', 'user1', False, self.root, 1)
        self.assertEqual(
            os.listdir(os.path.join(self.root, 'mnt', 'other', 'assets')), [])

    def test_admin_can_write_other_area(self):
        virtual, local, _ = save_upload_to_target(
            _file('x.csv'), '/mnt/other/assets', 'admin', True, self.root, 10 * 1024 * 1024)
        self.assertTrue(virtual.startswith('/mnt/other/assets/'))

    def test_collision_timestamped_not_clobbered(self):
        save_upload_to_target(_file('a.csv'), '/mnt/user1/d', 'user1', False, self.root, 10 * 1024 * 1024)
        virtual, local, _ = save_upload_to_target(
            _file('a.csv'), '/mnt/user1/d', 'user1', False, self.root, 10 * 1024 * 1024)
        self.assertIn('_a.csv', virtual)
        self.assertNotIn('_a.csv', self.root.replace('\\', '/') + '/')  # 名字不同
        d = os.path.join(self.root, 'mnt', 'user1', 'd')
        self.assertEqual(sorted(os.listdir(d)), sorted(['a.csv', os.path.basename(virtual)]))

    def test_too_large_rejected(self):
        with self.assertRaises(DatasetFileTooLarge):
            save_upload_to_target(_file('big.csv', b'x' * 200), '/mnt/user1/b', 'user1', False, self.root, 100)


if __name__ == '__main__':
    unittest.main()