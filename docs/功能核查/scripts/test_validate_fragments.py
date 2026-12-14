import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'validate_fragments.py')


def base_item(id_, group='基础能力'):
    return {'id': id_, 'group': group, 'row': '网络', 'li_text': '测试条目', 'underline': 'full'}


def base_fragment(id_='L1-1', **over):
    frag = {
        'id': id_, 'group': '基础能力', 'row': '网络', 'li_text': '测试条目',
        'underline': 'full', 'understanding': '按字面含义理解',
        'verdict': 'implemented',
        'evidence': [{'file': 'src/a.txt', 'line': 2, 'quote': '实现证据行'}],
        'missing': [], 'search_log': [], 'markers': [], 'notes': '',
    }
    frag.update(over)
    return frag


class ValidateFragmentsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        os.makedirs(os.path.join(self.tmp.name, 'src'))
        with open(os.path.join(self.tmp.name, 'src', 'a.txt'), 'w', encoding='utf-8') as f:
            f.write('第一行\n这是实现证据行\n最后一行\n')

    def run_validator(self, items, fragments):
        items_path = os.path.join(self.tmp.name, 'items.json')
        with open(items_path, 'w', encoding='utf-8') as f:
            json.dump(items, f, ensure_ascii=False)
        frag_paths = []
        for i, frag in enumerate(fragments):
            p = os.path.join(self.tmp.name, f'frag{i}.json')
            with open(p, 'w', encoding='utf-8') as f:
                json.dump(frag, f, ensure_ascii=False)
            frag_paths.append(p)
        proc = subprocess.run(
            [sys.executable, '-I', SCRIPT, '--items', items_path, '--repo', self.tmp.name] + frag_paths,
            capture_output=True, text=True,
        )
        result = json.loads(proc.stdout)
        return proc.returncode, result['violations']

    def test_valid_passes(self):
        rc, violations = self.run_validator([base_item('L1-1')], [[base_fragment()]])
        self.assertEqual(rc, 0, violations)
        self.assertEqual(violations, [])

    def test_missing_and_unexpected_ids(self):
        items = [base_item('L1-1'), base_item('L1-2')]
        rc, violations = self.run_validator(items, [[base_fragment('L1-1'), base_fragment('L9-9')]])
        self.assertEqual(rc, 1)
        self.assertTrue(any('MISSING_ID:L1-2' in v for v in violations))
        self.assertTrue(any('UNEXPECTED_ID:L9-9' in v for v in violations))

    def test_duplicate_id(self):
        items = [base_item('L1-1')]
        rc, violations = self.run_validator(items, [[base_fragment('L1-1'), base_fragment('L1-1')]])
        self.assertEqual(rc, 1)
        self.assertTrue(any('DUPLICATE_ID:L1-1' in v for v in violations))

    def test_field_mismatch_and_underline(self):
        items = [base_item('L1-1')]
        rc, violations = self.run_validator(items, [[base_fragment(underline='none')]])
        self.assertEqual(rc, 1)
        self.assertTrue(any('FIELD_MISMATCH:L1-1:underline' in v for v in violations))

    def test_empty_understanding(self):
        rc, violations = self.run_validator([base_item('L1-1')], [[base_fragment(understanding='  ')]])
        self.assertTrue(any('EMPTY_UNDERSTANDING:L1-1' in v for v in violations))

    def test_bad_evidence_line_and_quote(self):
        items = [base_item('L1-1'), base_item('L1-2')]
        frags = [
            base_fragment('L1-1', evidence=[{'file': 'src/a.txt', 'line': 99, 'quote': 'x'}]),
            base_fragment('L1-2', evidence=[{'file': 'src/a.txt', 'line': 2, 'quote': '不存在的引文'}]),
        ]
        rc, violations = self.run_validator(items, [frags])
        self.assertEqual(rc, 1)
        self.assertTrue(any('BAD_EVIDENCE:L1-1' in v for v in violations))
        self.assertTrue(any('BAD_EVIDENCE:L1-2' in v for v in violations))

    def test_partial_requires_missing(self):
        frag = base_fragment(verdict='partial', missing=[])
        rc, violations = self.run_validator([base_item('L1-1')], [[frag]])
        self.assertTrue(any('PARTIAL_NO_MISSING:L1-1' in v for v in violations))

    def test_missing_requires_searchlog_and_coverage(self):
        short_log = base_fragment(verdict='missing', evidence=[], search_log=['views 无结果'])
        rc, violations = self.run_validator([base_item('L1-1')], [[short_log]])
        self.assertTrue(any('MISSING_NO_SEARCHLOG:L1-1' in v for v in violations))

        thin = base_fragment(verdict='missing', evidence=[], search_log=[
            'views 无结果', 'models 无结果', 'init 无结果'])
        rc, violations = self.run_validator([base_item('L1-1')], [[thin]])
        self.assertTrue(any('SEARCHLOG_COVERAGE:L1-1' in v for v in violations))

        ok_log = base_fragment(verdict='missing', evidence=[], search_log=[
            'views 无结果', 'models 无结果', 'init 无结果', 'frontend 无结果', 'install 无结果'])
        rc, violations = self.run_validator([base_item('L1-1')], [[ok_log]])
        self.assertEqual(rc, 0, violations)


if __name__ == '__main__':
    unittest.main()
