"""datax 渲染函数契约测试：render_job_config 结构化渲染合法 DataX job json。

现状三缺陷（本测试组锁定其消除）：
1. str(columns) 产生单引号——渲染产物不是合法 JSON；
2. query_sql 在 argparse 定义但模板无占位、未接线；
3. ?useUnicode=true 后缀被无条件拼在所有引擎 jdbcUrl 上（MySQL 专用）。

运行：cd job-template && PYTHONPATH=job/datax ../.venv/bin/python -m unittest discover -s job/datax/tests
"""
import importlib.util
import json
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE_PATH = os.path.join(HERE, '..', 'start.py')

PLACEHOLDERS = ['READER', 'USERNAME', 'PASSWORD', 'HOST', 'DATABASE', 'TABLE', 'COLUMNS', 'OUTDIR', 'OUTNAME']


def load_module():
    # 按文件路径装载，start 模块名不进 sys.path
    spec = importlib.util.spec_from_file_location('datax_start', MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RenderJobConfigTest(unittest.TestCase):
    def setUp(self):
        self.m = load_module()
        self.render = self.m.render_job_config

    def test_mysql_full_args_render_valid_json(self):
        out = self.render('mysql', 'h:3306', 'db', 'train', ['a', 'b'], '', 'u', 'p',
                          '/mnt/admin/pipeline/example/data.csv')
        job = json.loads(out)  # 现状 str(columns) 单引号会在此抛 JSONDecodeError
        content = job['job']['content'][0]
        reader, writer = content['reader'], content['writer']
        self.assertEqual(reader['name'], 'mysqlreader')
        self.assertEqual(reader['parameter']['username'], 'u')
        self.assertEqual(reader['parameter']['connection'][0]['table'], ['train'])
        self.assertEqual(reader['parameter']['connection'][0]['jdbcUrl'],
                         'jdbc:mysql://h:3306/db?useUnicode=true&characterEncoding=utf8')
        self.assertEqual(reader['parameter']['column'], ['a', 'b'])
        self.assertEqual(writer['parameter']['header'], ['a', 'b'])
        self.assertEqual(writer['parameter']['path'], '/mnt/admin/pipeline/example')
        self.assertEqual(writer['parameter']['fileName'], 'data.csv')

    def test_non_mysql_jdbc_url_has_no_utf8_suffix(self):
        for db_type, host, want in (('postgresql', 'h:5432', 'jdbc:postgresql://h:5432/db'),
                                    ('clickhouse', 'h:8123', 'jdbc:clickhouse://h:8123/db')):
            job = json.loads(self.render(db_type, host, 'db', 't', ['c'], '', 'u', 'p', '/mnt/x/out.csv'))
            self.assertEqual(job['job']['content'][0]['reader']['parameter']['connection'][0]['jdbcUrl'], want)

    def test_query_sql_mode_replaces_table_and_column(self):
        job = json.loads(self.render('mysql', 'h:3306', 'db', '', [], 'select a,b from t limit 1',
                                     'u', 'p', '/mnt/x/out.csv'))
        param = job['job']['content'][0]['reader']['parameter']
        self.assertEqual(param['querySql'], 'select a,b from t limit 1')
        self.assertNotIn('column', param)
        self.assertNotIn('table', param['connection'][0])
        self.assertEqual(job['job']['content'][0]['writer']['parameter']['header'], [])

    def test_query_sql_and_table_both_missing_raises(self):
        with self.assertRaises(ValueError):
            self.render('mysql', 'h:3306', 'db', '', [], '', 'u', 'p', '/mnt/x/out.csv')

    def test_no_placeholder_residue_in_output(self):
        out = self.render('clickhouse', 'h:8123', 'db', 't', ['c'], '', 'u', 'p', '/mnt/x/o.csv')
        for ph in PLACEHOLDERS:
            self.assertNotIn('"%s"' % ph, out)  # 模板占位符若与渲染脱节会整串残留

    def test_template_placeholders_present(self):
        # 锁模板本身含全部占位符（防 to-csv.json 与渲染函数脱节漂移）
        with open(os.path.join(HERE, '..', 'to-csv.json')) as f:
            template = f.read()
        for ph in PLACEHOLDERS:
            self.assertIn(ph, template)


if __name__ == '__main__':
    unittest.main()
