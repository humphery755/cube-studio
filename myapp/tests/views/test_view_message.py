import os
import sys
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from unittest import mock

from flask import g
from myapp import app, appbuilder, conf, db
from myapp.utils.push import push_alert, record_message


def _mk_view():
    from myapp.views.view_message import Message_ModelView
    return next(v for v in appbuilder.baseviews if isinstance(v, Message_ModelView))


def _find_menu(entries, name):
    for entry in entries:
        if entry.get('name') == name:
            return entry
        found = _find_menu(entry.get('children', []), name)
        if found is not None:
            return found
    return None


class TestMessageMenu(unittest.TestCase):
    """首页菜单已注册消息中心列表入口。"""

    def test_message_menu_present(self):
        from myapp.views.home import Myapp
        view = next(v for v in appbuilder.baseviews if isinstance(v, Myapp))
        with app.test_request_context('/myapp/menu'):
            ret = view.menu()
            body = ret.get_json() if hasattr(ret, 'get_json') else ret
        item = _find_menu(body, 'message_list')
        self.assertIsNotNone(item)
        self.assertEqual(item['url'], '/message_modelview/api/')
        self.assertEqual(item['menu_type'], 'api')


def _cleanup():
    from myapp.models.model_message import Message
    db.session.query(Message).filter(Message.receiver.in_(['all', 'msg_reader', 'msg_admin'])).delete()
    db.session.commit()


def _seed(receiver='msg_reader', unread=True, source='test'):
    from myapp.models.model_message import Message
    row = Message(level='warning', title='测试标题', message='测试内容', source=source,
                  receiver=receiver, unread=unread, status='success')
    db.session.add(row)
    db.session.commit()
    return row


class TestPushAlert(unittest.TestCase):
    """push_alert：渠道未配置也留痕 + 广播转发 + 失败写失败态并上抛。"""

    def setUp(self):
        _cleanup()
        from myapp.models.model_message import Message
        db.session.query(Message).filter(Message.receiver == 'all').delete()
        db.session.commit()

    def tearDown(self):
        _cleanup()
        conf['PUSH_CHANNELS'] = {}

    def _ok_resp(self):
        resp = mock.Mock()
        resp.status_code = 200
        resp.json.return_value = {"errcode": 0, "errmsg": "ok"}
        return resp

    def test_records_all_row_even_without_channels(self):
        # 平台报警与渠道是否配置无关：无渠道也要落 message 表（首页未读数据源）
        from myapp.models.model_message import Message
        conf['PUSH_CHANNELS'] = {}
        push_alert('集群告警', '节点内存过高', level='warning', source='pushgateway')
        rows = db.session.query(Message).filter(Message.receiver == 'all').all()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].source, 'pushgateway')
        self.assertEqual(rows[0].unread, True)

    def test_forwards_to_broadcast_channels(self):
        from myapp.utils import push as push_mod
        conf['PUSH_CHANNELS'] = {"ops": {"type": "wechat", "webhook_url": "http://x"}}
        with mock.patch.object(push_mod.requests, "post", return_value=self._ok_resp()) as mpost:
            push_alert('告警', '内容', source='pushgateway')
        self.assertEqual(mpost.call_args[1]["json"]["msgtype"], "markdown")

    def test_channel_failure_writes_failed_row_and_raises(self):
        from myapp.models.model_message import Message
        from myapp.exceptions import MyappException
        from myapp.utils import push as push_mod
        conf['PUSH_CHANNELS'] = {"ops": {"type": "wechat", "webhook_url": "http://x"}}
        with mock.patch.object(push_mod.requests, "post", side_effect=OSError("unreachable")), \
                mock.patch.object(push_mod.logger, "error") as merr:
            with self.assertRaises(MyappException):
                push_alert('告警', '内容', source='pushgateway')
        rows = db.session.query(Message).filter(Message.receiver == 'all').all()
        statuses = {r.status for r in rows}
        self.assertEqual(statuses, {"success", "failed"})
        self.assertTrue(merr.called)  # ERROR 日志已写


def _get(id):
    # app context 退出时 flask_sqlalchemy 会 remove 掉 scoped session，断言需重查
    from myapp.models.model_message import Message
    return db.session.query(Message).get(id)


def _mk_user(username, is_admin=False):
    from types import SimpleNamespace
    return SimpleNamespace(username=username, is_admin=lambda: is_admin)


class TestMessageView(unittest.TestCase):
    """未读轮询(unread)/标记已读(read)/配置(cfg) 端点。"""

    @classmethod
    def setUpClass(cls):
        cls.view = _mk_view()

    def setUp(self):
        _cleanup()
        self._seed = _seed

    def tearDown(self):
        _cleanup()

    def test_cfg_reports_enable_flag(self):
        with app.app_context(), app.test_request_context():
            ret = self.view.cfg()
        enabled = ret["result"]["enabled"]
        self.assertEqual(enabled, bool(conf.get('ENABEL_ALERT_HOMEPAGE', False)))

    def test_unread_returns_own_rows(self):
        from myapp.models.model_message import Message
        seed_bc = Message(level='info', title='广播', message='公告', source='pushgateway',
                          receiver='all', unread=True, status='success')
        db.session.add(seed_bc)
        _seed('msg_reader', unread=True)
        _seed('msg_other', unread=True)  # 他人定向消息，不可见
        db.session.add(Message(level='info', title='已读', message='x', source='t',
                               receiver='msg_reader', unread=False, status='success'))
        db.session.commit()
        with app.app_context(), app.test_request_context():
            g.user = _mk_user('msg_reader')
            ret = self.view.unread()
        result = ret["result"]
        self.assertEqual(result["count"], 2)  # 自己的未读1 + 广播1
        titles = {r["title"] for r in result["rows"]}
        self.assertEqual(titles, {"广播", "测试标题"})

    def test_unread_scopes_away_others(self):
        from myapp.models.model_message import Message
        _seed('msg_reader', unread=True)
        db.session.add(Message(level='info', title='他人', message='x', source='t',
                               receiver='someone_else', unread=True, status='success'))
        db.session.commit()
        with app.app_context(), app.test_request_context():
            g.user = _mk_user('msg_reader')
            ret = self.view.unread()
        self.assertEqual(ret["result"]["count"], 1)
        self.assertEqual(ret["result"]["rows"][0]["title"], "测试标题")

    def test_read_marks_own_and_broadcast(self):
        from myapp.models.model_message import Message
        seed_own = _seed('msg_reader', unread=True)
        seed_bc = Message(level='info', title='广播', message='公告', source='pushgateway',
                          receiver='all', unread=True, status='success')
        db.session.add(seed_bc)
        db.session.commit()
        own_id, bc_id = seed_own.id, seed_bc.id
        with app.app_context(), app.test_request_context():
            g.user = _mk_user('msg_reader')
            self.view.read('%d,%d' % (own_id, bc_id))
        self.assertEqual(_get(own_id).unread, False)
        self.assertEqual(_get(bc_id).unread, False)

    def test_read_ignores_others_rows(self):
        # 他人定向消息不在可见集内，read 不应把它们标记已读
        seed_other = _seed('someone_else', unread=True)
        other_id = seed_other.id
        with app.app_context(), app.test_request_context():
            g.user = _mk_user('msg_reader')
            self.view.read('%d' % other_id)
        self.assertEqual(_get(other_id).unread, True)

    def test_unread_requires_login(self):
        with app.test_request_context():
            g.user = None
            ret = self.view.unread()
        self.assertEqual(ret.status_code, 401)

    def test_read_requires_login(self):
        with app.test_request_context():
            g.user = None
            ret = self.view.read('1')
        self.assertEqual(ret.status_code, 401)


if __name__ == '__main__':
    unittest.main()