"""S5 后端校验：item_type=project 的任务参数值必须是存在的项目组。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_task_project_arg.py'
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp.exceptions import MyappException
from myapp.views.view_task import validate_project_args

PROJECT_SCHEMA = {
    'type': 'str',
    'item_type': 'project',
}
PLAIN_SCHEMA = {'type': 'str', 'item_type': 'str'}
# 真实 job_template.args 是 {分组: {参数名: {type, item_type,...}}} 两层嵌套（种子全量形态）
NESTED = {'参数': {'owner_org': PROJECT_SCHEMA}}
NESTED_PLAIN = {'参数': {'x': PLAIN_SCHEMA}}


class ValidateProjectArgsTest(unittest.TestCase):
    def test_unknown_org_rejected(self):
        with self.assertRaisesRegex(MyappException, 'owner_org'):
            validate_project_args({'owner_org': 'not-exists'}, NESTED, ['public'])

    def test_known_org_passes(self):
        validate_project_args({'owner_org': 'public'}, NESTED, ['public'])

    def test_schema_without_project_untouched(self):
        validate_project_args({'x': 'anything'}, NESTED_PLAIN, [])

    def test_empty_value_passes(self):
        """可选参数留空不强制（存在性校验只管填了值的情况）。"""
        validate_project_args({'owner_org': ''}, NESTED, ['public'])

    def test_param_absent_passes(self):
        validate_project_args({}, NESTED, ['public'])

    def test_non_str_value_rejected(self):
        with self.assertRaisesRegex(MyappException, 'owner_org'):
            validate_project_args({'owner_org': 123}, NESTED, ['public'])

    def test_flat_schema_still_supported(self):
        """平铺形态（历史/手工 schema）兼容。"""
        with self.assertRaisesRegex(MyappException, 'owner_org'):
            validate_project_args({'owner_org': 'not-exists'}, {'owner_org': PROJECT_SCHEMA}, ['public'])


if __name__ == '__main__':
    unittest.main()
