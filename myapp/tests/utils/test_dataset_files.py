import datetime
import importlib.util
import io
import os
import shutil
import tempfile
import unittest

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE_PATH = os.path.join(HERE, '..', '..', 'utils', 'dataset_files.py')


def load_module():
    # 纯函数模块按文件路径直接装载，不引入 myapp 包（该模块本身不允许依赖 Flask）
    spec = importlib.util.spec_from_file_location('dataset_files', MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DatasetFilesTest(unittest.TestCase):
    def setUp(self):
        self.m = load_module()
        self.tmp = tempfile.mkdtemp(prefix='dataset_files_test_')
        # static 根即临时目录：mnt/、global/ 等子目录由各用例按需创建
        self.static_root = self.tmp
        os.makedirs(os.path.join(self.static_root, 'mnt'), exist_ok=True)
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _write(self, rel, content=b''):
        path = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        mode = 'wb' if isinstance(content, bytes) else 'w'
        with open(path, mode) as f:
            f.write(content)
        return path

    # ---------- 路径解析 ----------

    def test_resolve_local_path_maps_mnt_and_kubeflow_prefixes(self):
        f = self.m.resolve_local_path
        os.makedirs(os.path.join(self.static_root, 'mnt'), exist_ok=True)
        self.assertEqual(f('/mnt/a/b.csv', self.static_root), self.static_root + '/mnt/a/b.csv')
        self.assertEqual(f('/data/k8s/kubeflow/global/x.csv', self.static_root), self.static_root + '/global/x.csv')
        self.assertEqual(f('/data/k8s/kubeflow/dataset/y', self.static_root), self.static_root + '/dataset/y')

    def test_resolve_local_path_blocks_traversal_and_unknown_prefix(self):
        f = self.m.resolve_local_path
        os.makedirs(os.path.join(self.static_root, 'mnt'), exist_ok=True)
        # .. 穿越走出工作区（realpath 逃逸）必须拒绝
        with self.assertRaises(self.m.DatasetFileError):
            f('/mnt/../../escape/x.csv', self.static_root)
        with self.assertRaises(self.m.DatasetFileError):
            f('/data/k8s/kubeflow/../../escape', self.static_root)
        # 未知前缀不再原样放行（数据集路径只支持平台虚拟前缀）
        with self.assertRaises(self.m.DatasetFileError):
            f('/etc/passwd', self.static_root)

    def test_find_table_file_prefers_data_csv_in_directory(self):
        local_dir = os.path.dirname(self._write('mnt/demo/data.csv', 'a,b\n1,2\n'))
        self._write('mnt/demo/other.csv', 'a,b\n3,4\n')
        result = self.m.find_table_file('/mnt/demo', self.static_root)
        self.assertEqual(result, ('/mnt/demo/data.csv', os.path.join(local_dir, 'data.csv')))

    def test_find_table_file_returns_none_for_zip_only(self):
        zip_path = self._write('mnt/demo.zip', b'fake-zip')
        png_path = self._write('mnt/demo.png', b'fake-png')
        self.assertIsNone(self.m.find_table_file('/mnt/demo.zip\n/mnt/demo.png', self.static_root))

    def test_find_table_file_accepts_table_file_line(self):
        csv_path = self._write('mnt/demo/a.csv', 'a,b\n1,2\n')
        self.assertEqual(self.m.find_table_file('/mnt/demo/a.csv', self.static_root),
                         ('/mnt/demo/a.csv', csv_path))

    # ---------- 表格读取 ----------

    def test_read_table_supports_csv_tsv_json_jsonl(self):
        df = pd.DataFrame({'a': [1, 2], 'b': ['x', 'y']})
        csv_path = self._write('t.csv', df.to_csv(index=False))
        tsv_path = self._write('t.tsv', df.to_csv(index=False, sep='\t'))
        json_path = self._write('t.json', df.to_json(orient='records'))
        jsonl_path = self._write('t.jsonl', df.to_json(orient='records', lines=True))
        for path in (csv_path, tsv_path, json_path, jsonl_path):
            got = self.m.read_table(path)
            self.assertEqual(got.shape, (2, 2))
            self.assertEqual(list(got.columns), ['a', 'b'])
        # nrows 仅对 csv/tsv 生效
        self.assertEqual(len(self.m.read_table(csv_path, nrows=1)), 1)
        with self.assertRaises(ValueError):
            self.m.read_table(self._write('t.zip', b'x'))

    # ---------- profile 与 preview ----------

    def test_profile_dataframe_numeric_and_categorical(self):
        df = pd.DataFrame({
            'n': [1, 2, 3, 4],
            's': ['m', 'm', 'f', None],
        })
        cols = {c['name']: c for c in self.m.profile_dataframe(df)}
        n = cols['n']
        self.assertEqual(n['dtype'], 'int64')
        self.assertEqual(n['non_null'], 4)
        self.assertEqual(n['missing'], 0)
        self.assertEqual(n['missing_rate'], 0.0)
        self.assertEqual(n['nunique'], 4)
        self.assertEqual(n['stats']['mean'], 2.5)
        self.assertEqual(n['stats']['min'], 1)
        self.assertEqual(n['stats']['max'], 4)
        self.assertEqual(n['stats']['median'], 2.5)
        self.assertIsNone(n['top_values'])
        s = cols['s']
        self.assertEqual(s['non_null'], 3)
        self.assertEqual(s['missing_rate'], 0.25)
        self.assertIsNone(s['stats'])
        self.assertEqual(s['top_values'], [{'value': 'm', 'count': 2}, {'value': 'f', 'count': 1}])
        # 结果必须可直接 json 序列化
        import json
        json.dumps(self.m.profile_dataframe(df))

    def test_preview_rows_truncates_long_cells(self):
        long_value = 'a' * 201
        df = pd.DataFrame({'t': [long_value, 'ok'], 'u': [None, 1]})
        res = self.m.preview_rows(df, 2)
        self.assertEqual(len(res['rows']), 2)
        row0 = res['rows'][0]
        self.assertEqual(len(row0['row']['t']), 200)
        self.assertEqual(row0['truncated_cells'], ['t'])
        self.assertEqual(row0['row']['u'], '')
        self.assertEqual(res['rows'][1]['truncated_cells'], [])
        self.assertEqual(res['rows'][1]['row']['u'], 1)
        self.assertEqual(row0['row_idx'], 0)

    # ---------- 上传 ----------

    def test_clean_upload_filename_rejects_html_and_path(self):
        f = self.m.clean_upload_filename
        for bad in ('a.html', 'a.svg', 'a.exe', '../../etc/passwd', 'noext', ''):
            with self.assertRaises(self.m.DatasetFileError):
                f(bad)
        for good in ('a.csv', 'b.png', 'c.mp4', 'd.jsonl'):
            self.assertTrue(f(good).endswith(good))
        # 中文文件名被清洗为 ascii 骨架，但合法后缀保留
        self.assertTrue(f('数据.csv').endswith('.csv'))

    def test_build_upload_target_layout_and_prefix(self):
        now = datetime.datetime(2026, 12, 15, 10, 30, 20)
        virtual, local = self.m.build_upload_target('admin', 'a.csv', self.static_root, now)
        self.assertEqual(virtual, '/mnt/admin/dataset-upload/20261215103020_a.csv')
        self.assertEqual(local, os.path.join(self.static_root, 'mnt/admin/dataset-upload/20261215103020_a.csv'))
        with self.assertRaises(self.m.DatasetFileError):
            self.m.build_upload_target('a/../b', 'a.csv', self.static_root, now)

    def test_save_upload_stream_writes_chunks(self):
        dest = os.path.join(self.tmp, 'out/a.csv')
        size = self.m.save_upload_stream(io.BytesIO(b'12345'), dest, 10)
        self.assertEqual(size, 5)
        with open(dest, 'rb') as f:
            self.assertEqual(f.read(), b'12345')

    def test_save_upload_stream_over_limit_removes_partial_file(self):
        dest = os.path.join(self.tmp, 'out/a.csv')
        with self.assertRaises(self.m.DatasetFileTooLarge):
            self.m.save_upload_stream(io.BytesIO(b'x' * 11), dest, 10)
        self.assertFalse(os.path.exists(dest))


if __name__ == '__main__':
    unittest.main()
