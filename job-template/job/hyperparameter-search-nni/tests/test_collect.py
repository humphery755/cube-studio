"""S3 hyperparameter-search-nni 结果汇总测试（真 sqlite 临时库）。

运行：cd job-template && PYTHONPATH=job/hyperparameter-search-nni ../.venv/bin/python -m unittest discover -s job/hyperparameter-search-nni/tests
"""
import csv
import json
import os
import shutil
import sqlite3
import tempfile
import unittest

import launcher


def _make_db(path, trials):
    """按 NNI sqlite 契约建库：TrialJob(trialJobId,status,hyperParameters) + MetricData(trialJobId,type,data,timestamp)。"""
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE TrialJob (trialJobId TEXT, status TEXT, hyperParameters TEXT)')
    conn.execute('CREATE TABLE MetricData (trialJobId TEXT, type TEXT, data TEXT, timestamp INTEGER)')
    for i, (params, final) in enumerate(trials):
        tid = 'trial_%d' % i
        conn.execute('INSERT INTO TrialJob VALUES (?, ?, ?)', (tid, 'SUCCEEDED', json.dumps(params)))
        if final is not None:
            conn.execute('INSERT INTO MetricData VALUES (?, ?, ?, ?)',
                         (tid, 'FINAL', json.dumps(final), 1000 + i))
            conn.execute('INSERT INTO MetricData VALUES (?, ?, ?, ?)',
                         (tid, 'INTERMEDIATE', json.dumps({'acc': 0.1}), 999))
    conn.commit()
    conn.close()


class CollectResultsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_csv_and_metric_json_written(self):
        db = os.path.join(self.tmp, 'nni.sqlite')
        _make_db(db, [
            ({'lr': 0.001, 'bs': 32}, {'acc': 0.91}),
            ({'lr': 0.01, 'bs': 64}, {'acc': 0.87}),
        ])
        metric_path = os.path.join(self.tmp, 'metric.json')
        rows = launcher.collect_results(db, self.tmp, metric_path)
        self.assertEqual(rows, 2)

        csv_path = os.path.join(self.tmp, 'nni-result.csv')
        with open(csv_path, encoding='utf-8') as f:
            table = list(csv.DictReader(f))
        self.assertEqual(len(table), 2)
        self.assertEqual(table[0]['lr'], '0.001')
        self.assertEqual(table[0]['result'], '0.91')
        self.assertEqual(list(table[0].keys())[-1], 'result', 'result 须为末列')

        option = json.load(open(metric_path, encoding='utf-8'))
        self.assertEqual(option['metric_type'], 'echart-parallel')
        self.assertEqual(option['file_path'], csv_path)
        self.assertTrue(any(a.get('name') == 'result' for a in option['parallelAxis']))
        self.assertEqual(len(option['series'][0]['data']), 2)

    def test_no_final_metric_raises(self):
        db = os.path.join(self.tmp, 'nni.sqlite')
        _make_db(db, [({'lr': 0.001}, None)])
        with self.assertRaisesRegex(ValueError, 'FINAL'):
            launcher.collect_results(db, self.tmp, os.path.join(self.tmp, 'm.json'))

    def test_nan_metric_sanitized(self):
        db = os.path.join(self.tmp, 'nni.sqlite')
        _make_db(db, [({'lr': 0.001}, {'acc': float('nan')})])
        metric_path = os.path.join(self.tmp, 'metric.json')
        launcher.collect_results(db, self.tmp, metric_path)
        raw = open(metric_path, encoding='utf-8').read()
        self.assertNotIn('NaN', raw)
        json.loads(raw, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))

    def test_missing_db_raises(self):
        with self.assertRaisesRegex(ValueError, '不存在'):
            launcher.collect_results(os.path.join(self.tmp, 'nope.sqlite'), self.tmp,
                                     os.path.join(self.tmp, 'm.json'))


if __name__ == '__main__':
    unittest.main()
