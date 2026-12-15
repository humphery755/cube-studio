import importlib.util
import os
import shutil
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE_PATH = os.path.join(HERE, 'sync_example.py')


def load_module():
    spec = importlib.util.spec_from_file_location('sync_example', MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SyncExampleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src = os.path.join(self.tmp.name, 'src')
        self.dst = os.path.join(self.tmp.name, 'dst')
        os.makedirs(os.path.join(self.src, 'a', 'b'))
        for rel in ('a/one.txt', 'a/b/two.txt'):
            with open(os.path.join(self.src, rel), 'w', encoding='utf-8') as f:
                f.write('origin')

    def test_first_sync_copies_all(self):
        mod = load_module()
        mod.sync_example_files(self.src, self.dst)
        for rel in ('a/one.txt', 'a/b/two.txt'):
            self.assertTrue(os.path.isfile(os.path.join(self.dst, rel)))

    def test_existing_files_never_overwritten(self):
        mod = load_module()
        mod.sync_example_files(self.src, self.dst)
        user_file = os.path.join(self.dst, 'a', 'one.txt')
        with open(user_file, 'w', encoding='utf-8') as f:
            f.write('user-edited')
        mod.sync_example_files(self.src, self.dst)
        with open(user_file, encoding='utf-8') as f:
            self.assertEqual(f.read(), 'user-edited')

    def test_new_files_added_incrementally(self):
        mod = load_module()
        mod.sync_example_files(self.src, self.dst)
        with open(os.path.join(self.src, 'a', 'three.txt'), 'w', encoding='utf-8') as f:
            f.write('new-sample')
        mod.sync_example_files(self.src, self.dst)
        with open(os.path.join(self.dst, 'a', 'three.txt'), encoding='utf-8') as f:
            self.assertEqual(f.read(), 'new-sample')

    def test_user_files_never_deleted(self):
        mod = load_module()
        mod.sync_example_files(self.src, self.dst)
        orphan = os.path.join(self.dst, 'a', 'user-own.txt')
        with open(orphan, 'w', encoding='utf-8') as f:
            f.write('keep-me')
        shutil.rmtree(os.path.join(self.src, 'a', 'b'))
        mod.sync_example_files(self.src, self.dst)
        self.assertTrue(os.path.isfile(orphan))
        self.assertTrue(os.path.isfile(os.path.join(self.dst, 'a', 'b', 'two.txt')))


if __name__ == '__main__':
    unittest.main()
