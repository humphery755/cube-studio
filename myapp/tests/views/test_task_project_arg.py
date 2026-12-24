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


class ValidateProjectArgsTest(unittest.TestCase):
    def test_unknown_org_rejected(self):
        with self.assertRaisesRegex(MyappException, 'owner_org'):
            validate_project_args({'owner_org': 'not-exists'}, {'owner_org': PROJECT_SCHEMA}, ['public'])

    def test_known_org_passes(self):
        validate_project_args({'owner_org': 'public'}, {'owner_org': PROJECT_SCHEMA}, ['public'])

    def test_schema_without_project_untouched(self):
        validate_project_args({'x': 'anything'}, {'x': PLAIN_SCHEMA}, [])

    def test_empty_value_passes(self):
        """可选参数留空不强制（存在性校验只管填了值的情况）。"""
        validate_project_args({'owner_org': ''}, {'owner_org': PROJECT_SCHEMA}, ['public'])

    def test_param_absent_passes(self):
        validate_project_args({}, {'owner_org': PROJECT_SCHEMA}, ['public'])

    def test_non_str_value_rejected(self):
        with self.assertRaisesRegex(MyappException, 'owner_org'):
            validate_project_args({'owner_org': 123}, {'owner_org': PROJECT_SCHEMA}, ['public'])


if __name__ == '__main__':
    unittest.main()
