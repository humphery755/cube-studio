import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
README = os.path.join(ROOT, 'README.md')
SCRIPT = os.path.join(HERE, 'parse_feature_list.py')


class ParseFeatureListTest(unittest.TestCase):
    def run_parser(self):
        fd, out_path = tempfile.mkstemp(suffix='.json')
        os.close(fd)
        try:
            proc = subprocess.run(
                [sys.executable, '-I', SCRIPT, README, '--out', out_path],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with open(out_path, encoding='utf-8') as f:
                return json.load(f)
        finally:
            os.unlink(out_path)

    def test_item_count_and_schema(self):
        items = self.run_parser()
        self.assertEqual(len(items), 173)
        for item in items:
            self.assertEqual(set(item), {'id', 'group', 'row', 'li_text', 'underline'})
            self.assertIn(item['underline'], {'full', 'partial', 'none'})
            self.assertTrue(item['li_text'])
            self.assertTrue(item['group'])
            self.assertTrue(item['row'])

    def test_ids_unique(self):
        items = self.run_parser()
        ids = [item['id'] for item in items]
        self.assertEqual(len(ids), len(set(ids)))

    def test_data_rows_and_groups(self):
        items = self.run_parser()
        row_lines = {item['id'].split('-')[0] for item in items}
        self.assertEqual(len(row_lines), 57)
        self.assertEqual({item['group'] for item in items}, {
            '用户权限', '算力调度', '基础能力', '数据管理', '数据标注', '在线开发',
            '模型训练', '模型管理-推理服务', '监控', 'AIHUB', '大模型',
        })

    def test_unclosed_li_parsed(self):
        items = self.run_parser()
        row27 = [item for item in items if item['id'].startswith('L27-')]
        self.assertEqual(len(row27), 3)
        self.assertEqual(row27[0]['li_text'], '账号密码注册自动登录')
        self.assertEqual(row27[0]['underline'], 'none')

    def test_underline_partition(self):
        items = self.run_parser()
        counts = {'full': 0, 'partial': 0, 'none': 0}
        for item in items:
            counts[item['underline']] += 1
        self.assertEqual(counts['full'] + counts['partial'] + counts['none'], 173)


if __name__ == '__main__':
    unittest.main()
