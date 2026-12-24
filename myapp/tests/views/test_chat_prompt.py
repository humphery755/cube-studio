import os
import sys
import unittest


def _load_view_chat():
    # view_chat 属于应用视图，导入需要数据库连接（.env.local 的 MYSQL_* 经 phase1_env 构造）
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
    from phase1_env import ensure_mysql_service
    ensure_mysql_service()
    from myapp.views import view_chat
    return view_chat


class BuildMessagesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.view_chat = _load_view_chat()

    def test_without_system_prompt_keeps_single_user_message(self):
        messages = self.view_chat.build_messages('你好', '')
        self.assertEqual(messages, [{'role': 'user', 'content': '你好'}])

    def test_with_system_prompt_prepends_system_message(self):
        messages = self.view_chat.build_messages('你好', '你是平台助手')
        self.assertEqual(messages, [
            {'role': 'system', 'content': '你是平台助手'},
            {'role': 'user', 'content': '你好'},
        ])


if __name__ == '__main__':
    unittest.main()
