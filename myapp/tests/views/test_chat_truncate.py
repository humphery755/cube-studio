"""M8 chat truncate 后端单测：Redis 会话历史截断 + sync_chatlog 同步删除。

验收口径：截断长度正确；keep 非法显式 400；session 不存在业务降级文案；
sync_chatlog=true 同步删对应 ChatLog 行（限当前用户）；默认不动 ChatLog。
mock redis cache 与 db，不触真实 Redis/库。
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
from phase1_env import ensure_mysql_service
ensure_mysql_service()

from myapp import app
from myapp.views import view_chat
from myapp.views.chat_session_mixin import (
    SESSION_NOT_FOUND_MESSAGE,
    compute_truncate,
    parse_keep,
)


def call_truncate(session_id='s1', body=None):
    """带请求上下文与 mock g.user 调用 truncate 端点，返回 (status_code, response_json)。"""
    view_module = view_chat
    from myapp.views.view_chat import Chat_View
    with app.test_request_context(
        '/chat_modelview/api/truncate/%s' % session_id,
        method='POST', json=body or {},
    ), mock.patch.object(view_module, 'cache') as mock_cache, \
        mock.patch.object(view_module, 'g') as mock_g:
        mock_g.user.username = 'tester'
        response = Chat_View().truncate_session(session_id)
    if isinstance(response, tuple):
        return response[1], response[0].json
    return 200, response.json


class ParseKeepTest(unittest.TestCase):
    def test_valid_int(self):
        self.assertEqual(parse_keep({'keep': 3}), 3)

    def test_valid_digit_string(self):
        self.assertEqual(parse_keep({'keep': '3'}), 3)

    def test_missing_is_invalid(self):
        self.assertIsNone(parse_keep({}))

    def test_negative_is_invalid(self):
        self.assertIsNone(parse_keep({'keep': -1}))

    def test_zero_is_valid(self):
        self.assertEqual(parse_keep({'keep': 0}), 0)

    def test_non_int_is_invalid(self):
        self.assertIsNone(parse_keep({'keep': 'abc'}))
        self.assertIsNone(parse_keep({'keep': 1.5}))
        self.assertIsNone(parse_keep({'keep': True}))  # bool 是 int 子类，须排除
        self.assertIsNone(parse_keep(None))


class ComputeTruncateTest(unittest.TestCase):
    def test_keeps_first_n(self):
        history = [('q1', 'a1'), ('q2', 'a2'), ('q3', 'a3')]
        kept, removed = compute_truncate(history, 2)
        self.assertEqual(kept, [('q1', 'a1'), ('q2', 'a2')])
        self.assertEqual(removed, [('q3', 'a3')])

    def test_keep_beyond_length(self):
        kept, removed = compute_truncate([('q1', 'a1')], 5)
        self.assertEqual(kept, [('q1', 'a1')])
        self.assertEqual(removed, [])

    def test_empty_history(self):
        self.assertEqual(compute_truncate([], 2), ([], []))


class TruncateEndpointTest(unittest.TestCase):
    """端点级行为：mock myapp.cache（mixin 内部 from myapp import cache 按调用时解析）。"""

    HISTORY = [('q1', 'a1'), ('q2', 'a2'), ('q3', 'a3'), ('q4', 'a4'), ('q5', 'a5')]

    def _mock_cache(self, mock_cache):
        mock_cache.get.return_value = list(self.HISTORY)
        return mock_cache

    def test_truncate_keeps_first_n(self):
        with mock.patch('myapp.cache') as mock_cache:
            self._mock_cache(mock_cache)
            status, body = call_truncate('s1', {'keep': 2})
        self.assertEqual(status, 200)
        self.assertEqual(body['status'], 0)
        result = body['result'][0]
        self.assertEqual(result['kept'], 2)
        self.assertEqual(result['removed'], 3)
        mock_cache.set.assert_called_once()
        self.assertEqual(mock_cache.set.call_args[0][0], 'chat_s1')
        self.assertEqual(mock_cache.set.call_args[0][1], [('q1', 'a1'), ('q2', 'a2')])

    def test_keep_invalid_returns_explicit_400(self):
        for bad in ({}, {'keep': -1}, {'keep': 'abc'}, {'keep': 1.5}):
            status, body = call_truncate('s1', bad)
            self.assertEqual(status, 400, bad)
            self.assertEqual(body['status'], 1)
            self.assertIn('keep', body['message'])

    def test_session_missing_business_degradation_message(self):
        with mock.patch('myapp.cache') as mock_cache:
            mock_cache.get.return_value = None
            status, body = call_truncate('ghost', {'keep': 1})
        self.assertEqual(status, 200)  # 业务降级非系统错误
        self.assertEqual(body['status'], 0)
        self.assertEqual(body['message'], SESSION_NOT_FOUND_MESSAGE)
        self.assertIn('会话不存在', body['message'])
        mock_cache.set.assert_not_called()

    def test_default_no_chatlog_touch(self):
        # 默认 sync_chatlog=false：不动 ChatLog
        with mock.patch('myapp.cache') as mock_cache, \
            mock.patch('myapp.views.chat_session_mixin.delete_chatlog_rows') as mock_delete:
            self._mock_cache(mock_cache)
            status, body = call_truncate('s1', {'keep': 2})
        self.assertEqual(status, 200)
        mock_delete.assert_not_called()

    def test_sync_chatlog_deletes_matched_rows(self):
        with mock.patch('myapp.cache') as mock_cache, \
            mock.patch('myapp.views.chat_session_mixin.delete_chatlog_rows') as mock_delete:
            self._mock_cache(mock_cache)
            mock_delete.return_value = [11, 12, 13]
            status, body = call_truncate('s1', {'keep': 2, 'sync_chatlog': True, 'chat_id': 7})
        self.assertEqual(status, 200)
        self.assertEqual(body['result'][0]['deleted_chatlog_ids'], [11, 12, 13])
        mock_delete.assert_called_once()
        kwargs = mock_delete.call_args
        # 删除范围限定当前用户与场景
        self.assertEqual(kwargs[0][0], 'tester')
        self.assertEqual(kwargs[0][1], 7)
        # 被删条目即被截掉的 3 条
        self.assertEqual(kwargs[0][2], [('q3', 'a3'), ('q4', 'a4'), ('q5', 'a5')])


class DeleteChatlogRowsTest(unittest.TestCase):
    def test_empty_removed_noop(self):
        with mock.patch('myapp.db') as mock_db:
            from myapp.views.chat_session_mixin import delete_chatlog_rows
            self.assertEqual(delete_chatlog_rows('u', 1, []), [])
        mock_db.session.query.assert_not_called()

    def test_rows_deleted_with_chat_id_scope(self):
        fake_row = mock.Mock(id=42)
        with mock.patch('myapp.db') as mock_db:
            from myapp.views.chat_session_mixin import delete_chatlog_rows
            mock_db.session.query.return_value.filter_by.return_value.filter_by.return_value.all.return_value = [fake_row]
            deleted = delete_chatlog_rows('tester', 7, [('q3', 'a3')])
        self.assertEqual(deleted, [42])
        mock_db.session.delete.assert_called_once_with(fake_row)
        mock_db.session.commit.assert_called_once()

    def test_db_error_rolls_back_and_raises(self):
        with mock.patch('myapp.db') as mock_db:
            from myapp.views.chat_session_mixin import delete_chatlog_rows
            mock_db.session.query.return_value.filter_by.return_value.filter_by.return_value.all.side_effect = RuntimeError('db down')
            with self.assertRaises(RuntimeError):
                delete_chatlog_rows('tester', 7, [('q3', 'a3')])
        mock_db.session.rollback.assert_called_once()


if __name__ == '__main__':
    unittest.main()