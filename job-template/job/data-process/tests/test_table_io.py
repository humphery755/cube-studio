import os
import shutil
import tempfile
import unittest

import pandas as pd

from table_io import parse_input_list, read_table, resolve_columns, write_table


class TableIoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='data_process_test_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _csv(self, name, content):
        path = os.path.join(self.tmp, name)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(content)
        return path

    def test_parse_input_list_plain_json_and_comma(self):
        # 平台可能把 list 参数序列化成 JSON 数组字符串，也允许逗号分隔与多次出现
        self.assertEqual(parse_input_list(['a.csv', 'b.csv,c.csv']), ['a.csv', 'b.csv', 'c.csv'])
        self.assertEqual(parse_input_list(['["a.csv", "b.csv"]']), ['a.csv', 'b.csv'])
        self.assertEqual(parse_input_list(['a.csv\nb.csv']), ['a.csv', 'b.csv'])

    def test_parse_input_list_empty_raises(self):
        with self.assertRaises(ValueError):
            parse_input_list([])
        with self.assertRaises(ValueError):
            parse_input_list(['  '])
        with self.assertRaises(ValueError):
            parse_input_list(['[bad json'])

    def test_read_table_unknown_suffix_raises(self):
        path = self._csv('t.zip', 'fake')
        with self.assertRaises(ValueError):
            read_table(path)

    def test_write_table_creates_parent_dir(self):
        dest = os.path.join(self.tmp, 'sub/dir/out.csv')
        write_table(pd.DataFrame({'a': [1]}), dest)
        df = read_table(dest)
        self.assertEqual(list(df['a']), [1])

    def test_resolve_columns_missing_raises(self):
        df = pd.DataFrame({'a': [1], 'b': ['x']})
        self.assertEqual(resolve_columns(df, None), ['a', 'b'])
        self.assertEqual(resolve_columns(df, 'a,b'), ['a', 'b'])
        self.assertEqual(resolve_columns(df, None, numeric_only=True), ['a'])
        with self.assertRaises(ValueError) as ctx:
            resolve_columns(df, 'a,nope')
        self.assertIn('nope', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
