import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'generate_docs.py')

VERDICTS = ['implemented', 'partial', 'missing', 'external', 'unverifiable']


def fragment(id_, group, verdict, **over):
    entry = {
        'id': id_, 'group': group, 'row': '测试功能行', 'li_text': f'条目 {id_}',
        'underline': 'none', 'understanding': '测试理解口径',
        'verdict': verdict, 'evidence': [], 'missing': [], 'search_log': [],
        'markers': [], 'notes': '',
    }
    entry.update(over)
    return entry


class GenerateDocsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.frag_dir = os.path.join(self.tmp.name, 'fragments')
        self.out_dir = os.path.join(self.tmp.name, 'out')
        os.makedirs(self.frag_dir)
        frag_a = [
            fragment('L1-1', '用户权限', 'implemented', evidence=[
                {'file': 'myapp/views/view_user_role.py', 'line': 42, 'quote': '实现引文<x>|管道'}],
                markers=['商业版种子注册']),
            fragment('L2-1', '用户权限', 'missing', search_log=[
                'views 无结果', 'models 无结果', 'init 无结果', 'install 无结果']),
        ]
        frag_b = [
            fragment('L3-1', '大模型', 'external', evidence=[
                {'file': 'myapp/views/view_chat.py', 'line': 7, 'quote': '外部对接'}],
                markers=[]),
            fragment('L4-1', '大模型', 'unverifiable', notes='数量宣称'),
            fragment('L5-1', '大模型', 'partial', evidence=[
                {'file': 'myapp/views/view_chat.py', 'line': 9, 'quote': '部分实现'}],
                missing=['缺失子能力']),
        ]
        for name, data in (('用户权限', frag_a), ('大模型', frag_b)):
            with open(os.path.join(self.frag_dir, f'{name}.frozen.json'), 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False)
        self.proc = subprocess.run(
            [sys.executable, '-I', SCRIPT, '--fragments', self.frag_dir, '--out', self.out_dir],
            capture_output=True, text=True,
        )

    def read(self, *parts):
        with open(os.path.join(self.out_dir, *parts), encoding='utf-8') as f:
            return f.read()

    def test_tables_cover_all_items_and_map_verdicts(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr)
        table = self.read('01-核对总表', '01-用户权限.md')
        self.assertIn('L1-1', table)
        self.assertIn('✅ 已实现', table)
        self.assertIn('🔴 未实现', table)
        self.assertIn('myapp/views/view_user_role.py:42', table)
        self.assertIn('实现引文', table)
        self.assertIn('views 无结果', table)
        self.assertIn('商业版种子注册', table)

    def test_quote_escaping_by_context(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr)
        table = self.read('01-核对总表', '01-用户权限.md')
        doc = self.read('02-逆向需求文档', '01-用户权限.md')
        # 表格上下文：HTML 转义 + 管道转义
        self.assertIn('实现引文&lt;x&gt;\\|管道', table)
        # bullet 上下文：HTML 转义、不转义管道
        self.assertIn('实现引文&lt;x&gt;|管道', doc)
        self.assertNotIn('实现引文&lt;x&gt;\\|', doc)

    def test_reverse_doc_only_implemented_and_partial(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr)
        doc = self.read('02-逆向需求文档', '01-用户权限.md')
        self.assertIn('L1-1', doc)
        self.assertNotIn('L2-1', doc)
        self.assertIn('实现链路', doc)

    def test_index_and_group_files(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr)
        index = self.read('01-核对总表', '00-索引.md')
        self.assertIn('用户权限', index)
        self.assertIn('大模型', index)
        self.assertTrue(os.path.isfile(os.path.join(self.out_dir, '01-核对总表', '02-大模型.md')))
        self.assertTrue(os.path.isfile(os.path.join(self.out_dir, '02-逆向需求文档', '02-大模型.md')))

    def test_unverifiable_note_rendered(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr)
        table = self.read('01-核对总表', '02-大模型.md')
        self.assertIn('⚪ 无法静态核实', table)
        self.assertIn('数量宣称', table)
        self.assertIn('🔗 仓库外对接', table)

    def test_gap_list_sections(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr)
        gap = self.read('03-缺口清单.md')
        self.assertIn('A 开源版内缺口', gap)
        self.assertIn('B 商业版或仓库外功能', gap)
        a_section, b_section = gap.split('B 商业版或仓库外功能')
        self.assertIn('L2-1', a_section)
        self.assertIn('L5-1', a_section)
        self.assertNotIn('L1-1', a_section)
        self.assertIn('L3-1', b_section)
        self.assertIn('L1-1', b_section)

    def test_report_crosstab_denominators(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr)
        report = self.read('04-README属实性报告.md')
        self.assertIn('可判定', report)
        self.assertIn('下划线', report)
        self.assertIn('商业版', report)
        self.assertIn('分母', report)
        self.assertIn('敏感性', report)

    def test_unverifiable_row_excluded_from_ratio(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr)
        report = self.read('04-README属实性报告.md')
        self.assertIn('| ⚪ 无法静态核实 | 1 | — |', report)


if __name__ == '__main__':
    unittest.main()
