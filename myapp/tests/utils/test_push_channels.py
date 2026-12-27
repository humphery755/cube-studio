import os
import sys
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE（与其它 utils 测试同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from unittest import mock

from myapp import app, conf
from myapp.exceptions import MyappException
from myapp.utils import push as push_mod
from myapp.utils.push import (
    send_wechat,
    send_dingtalk,
    send_feishu,
    send_webhook,
    push,
    _match_channels,
    _dingtalk_sign,
)


def _mock_post_ok(payload_return=None):
    resp = mock.Mock()
    resp.status_code = 200
    if payload_return is not None:
        resp.json.return_value = payload_return
    return resp


class TestProtocolFormats(unittest.TestCase):
    """三家预设与通用 webhook 按各自官方协议 POST（mock requests 格式断言）。"""

    def test_wechat_markdown_payload(self):
        with mock.patch.object(push_mod.requests, "post") as mpost:
            mpost.return_value = _mock_post_ok({"errcode": 0, "errmsg": "ok"})
            send_wechat("http://wx", "# 标题\n正文")
        args, kw = mpost.call_args
        self.assertEqual(args[0], "http://wx")
        self.assertEqual(kw["json"], {"msgtype": "markdown", "markdown": {"content": "# 标题\n正文"}})

    def test_wechat_errcode_failure_raises(self):
        with mock.patch.object(push_mod.requests, "post") as mpost:
            mpost.return_value = _mock_post_ok({"errcode": 45009, "errmsg": "qps"})
            with self.assertRaises(MyappException):
                send_wechat("http://wx", "x")

    def test_dingtalk_markdown_payload(self):
        with mock.patch.object(push_mod.requests, "post") as mpost:
            mpost.return_value = _mock_post_ok({"errcode": 0, "errmsg": "ok"})
            send_dingtalk("http://dt/robot/send?access_token=abc", "标题", "正文")
        args, kw = mpost.call_args
        self.assertEqual(args[0], "http://dt/robot/send?access_token=abc")
        self.assertEqual(kw["json"], {"msgtype": "markdown",
                                      "markdown": {"title": "标题", "text": {"content": "正文"}}})

    def test_dingtalk_sign_appends_timestamp_and_sign(self):
        signed = _dingtalk_sign("http://dt/robot/send?access_token=abc", "SECRET")
        self.assertIn("&timestamp=", signed)
        self.assertIn("&sign=", signed)
        # 签名段是 urlencoded base64(HMAC-SHA256)
        sign = signed.split("sign=", 1)[1]
        self.assertNotIn("+", sign)

    def test_dingtalk_with_secret_passes_signed_url(self):
        with mock.patch.object(push_mod.requests, "post") as mpost:
            mpost.return_value = _mock_post_ok({"errcode": 0, "errmsg": "ok"})
            send_dingtalk("http://dt/robot/send?access_token=abc", "标题", "正文", secret="SECRET")
        self.assertIn("timestamp=", mpost.call_args[0][0])
        self.assertIn("sign=", mpost.call_args[0][0])

    def test_feishu_interactive_card_payload(self):
        with mock.patch.object(push_mod.requests, "post") as mpost:
            mpost.return_value = _mock_post_ok({"code": 0, "msg": "success"})
            send_feishu("http://fs", "标题", "正文")
        args, kw = mpost.call_args
        self.assertEqual(args[0], "http://fs")
        self.assertEqual(kw["json"]["msg_type"], "interactive")
        self.assertEqual(kw["json"]["card"]["header"]["title"]["content"], "标题")
        self.assertEqual(kw["json"]["card"]["elements"][0]["content"], "正文")

    def test_feishu_status_code_field(self):
        # 旧版飞书返回 StatusCode 字段
        with mock.patch.object(push_mod.requests, "post") as mpost:
            mpost.return_value = _mock_post_ok({"StatusCode": 0, "StatusMessage": "ok"})
            send_feishu("http://fs", "标题", "正文")  # 不抛异常

    def test_webhook_generic_2xx_success(self):
        with mock.patch.object(push_mod.requests, "post") as mpost:
            mpost.return_value = _mock_post_ok()
            send_webhook("http://hook", "内容", "标题")
        self.assertEqual(mpost.call_args[1]["json"], {"title": "标题", "content": "内容"})

    def test_webhook_body_template_renders(self):
        with mock.patch.object(push_mod.requests, "post") as mpost:
            mpost.return_value = _mock_post_ok()
            send_webhook("http://hook", "内容", "标题",
                         body_template='{"text": "$content", "t": "$title"}')
        self.assertEqual(mpost.call_args[1]["json"], {"text": "内容", "t": "标题"})

    def test_webhook_non_2xx_raises(self):
        with mock.patch.object(push_mod.requests, "post") as mpost:
            resp = mock.Mock()
            resp.status_code = 500
            resp.text = "boom"
            mpost.return_value = resp
            with self.assertRaises(MyappException):
                send_webhook("http://hook", "内容", "标题")


class TestChannelMatching(unittest.TestCase):

    def test_broadcast_channel_matches_all(self):
        conf["PUSH_CHANNELS"] = {"ops": {"type": "wechat", "webhook_url": "http://x"}}
        try:
            matched = _match_channels(["user_a"])
            self.assertEqual([n for n, _ in matched], ["ops"])
        finally:
            conf["PUSH_CHANNELS"] = {}

    def test_receiver_restricted_channel_only_matches_its_receivers(self):
        conf["PUSH_CHANNELS"] = {
            "team1": {"type": "wechat", "webhook_url": "http://x", "receivers": ["a", "b"]},
            "ops": {"type": "wechat", "webhook_url": "http://y"},
        }
        try:
            matched = _match_channels(["b"])
            names = [n for n, _ in matched]
            self.assertIn("team1", names)
            matched2 = _match_channels(["c"])
            names2 = [n for n, _ in matched2]
            self.assertNotIn("team1", names2)
            self.assertIn("ops", names2)  # 广播渠道命中所有
        finally:
            conf["PUSH_CHANNELS"] = {}


class TestPushFailureSemantics(unittest.TestCase):
    """发送失败=写 Message 表失败态 + ERROR 日志 + 上抛（禁 WARN 后视为成功）。"""

    def _cleanup(self):
        from myapp.models.model_message import Message
        from myapp import db
        db.session.query(Message).filter(Message.receiver.in_(["test_push_user", "other_user"])).delete()
        db.session.commit()

    def setUp(self):
        self._cleanup()

    def tearDown(self):
        self._cleanup()
        conf["PUSH_CHANNELS"] = {}

    def test_network_error_writes_failed_row_and_raises(self):
        from myapp.models.model_message import Message
        from myapp import db
        conf["PUSH_CHANNELS"] = {"ops": {"type": "wechat", "webhook_url": "http://x"}}
        with mock.patch.object(push_mod.requests, "post", side_effect=OSError("conn refused")), \
                mock.patch.object(push_mod.logger, "error") as merr:
            with self.assertRaises(MyappException):
                push(["test_push_user"], "标题", "网络不通", source="test", level="warning")
        rows = db.session.query(Message).filter(Message.receiver == "test_push_user").all()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].status, "failed")
        self.assertIn("conn refused", rows[0].err_msg)
        merr.assert_called_once()  # ERROR 日志已写

    def test_non_2xx_writes_failed_row_and_raises(self):
        from myapp.models.model_message import Message
        from myapp import db
        conf["PUSH_CHANNELS"] = {"ops": {"type": "webhook", "webhook_url": "http://x"}}
        resp = mock.Mock()
        resp.status_code = 503
        resp.text = "unavailable"
        with mock.patch.object(push_mod.requests, "post", return_value=resp), \
                mock.patch.object(push_mod.logger, "error") as merr:
            with self.assertRaises(MyappException):
                push(["test_push_user"], "标题", "下游挂了", source="test")
        rows = db.session.query(Message).filter(Message.receiver == "test_push_user").all()
        self.assertEqual(rows[0].status, "failed")
        self.assertIn("503", rows[0].err_msg)

    def test_no_matching_channel_warns_not_raise(self):
        # 未配置命中渠道=业务降级：WARN 不抛异常（业务降级路径，非系统错误）
        from myapp.models.model_message import Message
        from myapp import db
        conf["PUSH_CHANNELS"] = {}
        with mock.patch.object(push_mod.logger, "warning") as mwarn:
            result = push(["test_push_user"], "标题", "没渠道", source="test")
        self.assertEqual(result, [])
        self.assertEqual(db.session.query(Message).filter(Message.receiver == "test_push_user").count(), 0)
        self.assertTrue(mwarn.called)

    def test_success_writes_success_row_no_raise(self):
        from myapp.models.model_message import Message
        from myapp import db
        conf["PUSH_CHANNELS"] = {"ops": {"type": "wechat", "webhook_url": "http://x"}}
        with mock.patch.object(push_mod.requests, "post",
                               return_value=_mock_post_ok({"errcode": 0, "errmsg": "ok"})):
            push(["test_push_user"], "标题", "发送成功", source="test")
        rows = db.session.query(Message).filter(Message.receiver == "test_push_user").all()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].status, "success")
        self.assertEqual(rows[0].unread, True)
        self.assertEqual(rows[0].title, "标题")

    def test_success_writes_one_row_per_receiver(self):
        from myapp.models.model_message import Message
        from myapp import db
        conf["PUSH_CHANNELS"] = {"ops": {"type": "webhook", "webhook_url": "http://x"}}
        with mock.patch.object(push_mod.requests, "post", return_value=_mock_post_ok()):
            push(["test_push_user", "other_user"], "T", "内容", source="test")
        rows = db.session.query(Message).filter(
            Message.receiver.in_(["test_push_user", "other_user"])).all()
        self.assertEqual(len(rows), 2)

    def test_partial_failure_records_both_rows_and_raises(self):
        # 渠道1成功、渠道2失败：两渠道各留一条记录，且上抛
        from myapp.models.model_message import Message
        from myapp import db
        conf["PUSH_CHANNELS"] = {
            "ok": {"type": "webhook", "webhook_url": "http://ok"},
            "bad": {"type": "webhook", "webhook_url": "http://bad"},
        }
        with mock.patch.object(push_mod.requests, "post", side_effect=[
            _mock_post_ok(), OSError("timeout")]):
            with self.assertRaises(MyappException):
                push(["test_push_user"], "T", "内容", source="test")
        rows = db.session.query(Message).filter(Message.receiver == "test_push_user").all()
        statuses = {r.status for r in rows}
        self.assertEqual(statuses, {"success", "failed"})


class TestProjectWiring(unittest.TestCase):
    """project.py 四函数接线真实化（push_admin/push_message/push_resource_apply/approve）。"""

    def _seed_task(self):
        from types import SimpleNamespace
        return SimpleNamespace(
            id=999, name="t1", created_by="zhangsan",
            resource_cpu="4", resource_memory="16G", resource_gpu="1")

    def _cleanup(self):
        from myapp.models.model_message import Message
        from myapp import db
        db.session.query(Message).filter(
            Message.receiver.in_(["admin", "zhangsan", "lisi"])).delete()
        db.session.commit()

    def setUp(self):
        self._cleanup()

    def tearDown(self):
        self._cleanup()
        conf["PUSH_CHANNELS"] = {}

    def test_push_admin_sends_to_admin_receiver(self):
        from myapp import project
        conf["PUSH_CHANNELS"] = {"ops": {"type": "webhook", "webhook_url": "http://x"}}
        with mock.patch.object(push_mod.requests, "post", return_value=_mock_post_ok()) as mpost:
            project.push_admin("平台告警：节点负载过高")
            self.assertEqual(mpost.call_args[1]["json"]["content"], "平台告警：节点负载过高")

    def test_push_admin_writes_admin_message_row(self):
        from myapp import project
        from myapp.models.model_message import Message
        from myapp import db
        conf["PUSH_CHANNELS"] = {"ops": {"type": "webhook", "webhook_url": "http://x"}}
        with mock.patch.object(push_mod.requests, "post", return_value=_mock_post_ok()):
            project.push_admin("节点告警")
        row = db.session.query(Message).filter(Message.receiver == "admin").first()
        self.assertIsNotNone(row)
        self.assertEqual(row.source, "admin")
        self.assertEqual(row.status, "success")

    def test_push_message_string_receivers_splits(self):
        from myapp import project
        from myapp.models.model_message import Message
        from myapp import db
        conf["PUSH_CHANNELS"] = {"ops": {"type": "webhook", "webhook_url": "http://x"}}
        with mock.patch.object(push_mod.requests, "post", return_value=_mock_post_ok()):
            project.push_message("zhangsan, lisi", "任务完成通知")
        rows = db.session.query(Message).filter(Message.receiver.in_(["zhangsan", "lisi"])).all()
        self.assertEqual(len(rows), 2)

    def test_push_resource_apply_messages_admin_and_writes_row(self):
        from myapp import project
        from myapp.models.model_message import Message
        from myapp import db
        conf["PUSH_CHANNELS"] = {"ops": {"type": "webhook", "webhook_url": "http://x"}}
        task = self._seed_task()
        with mock.patch("myapp.project._resolve_resource_object", return_value=(task, "任务")), \
                mock.patch.object(push_mod.requests, "post", return_value=_mock_post_ok()):
            project.push_resource_apply(task_id=999)
        row = db.session.query(Message).filter(Message.source == "approval").first()
        self.assertIsNotNone(row)
        self.assertEqual(row.receiver, "admin")  # 默认按 admin 审批人投递
        self.assertIn("zhangsan", row.message)
        self.assertIn("GPU", row.message)

    def test_push_resource_approve_notifies_applicant_result(self):
        from myapp import project
        from myapp.models.model_message import Message
        from myapp import db
        conf["PUSH_CHANNELS"] = {"ops": {"type": "webhook", "webhook_url": "http://x"}}
        task = self._seed_task()
        with mock.patch("myapp.project._resolve_resource_object", return_value=(task, "任务")), \
                mock.patch.object(push_mod.requests, "post", return_value=_mock_post_ok()):
            project.push_resource_approve(task_id=999, result="approved")
        row = db.session.query(Message).filter(Message.receiver == "zhangsan").first()
        self.assertIsNotNone(row)
        self.assertIn("已通过", row.message)

    def test_push_resource_apply_without_object_uses_default_describe(self):
        # 未关联资源对象：走默认描述投递 admin，不误报对象不存在（_resolve_resource_object 真实路径）
        from myapp import project
        conf["PUSH_CHANNELS"] = {"ops": {"type": "webhook", "webhook_url": "http://x"}}
        with mock.patch.object(push_mod.requests, "post", return_value=_mock_post_ok()) as mpost:
            project.push_resource_apply()
            self.assertEqual(mpost.call_args[1]["json"]["content"], "收到资源申请（未关联资源对象）")

    def test_push_resource_approve_unknown_id_raises(self):
        # 传入的 id 查不到对象：显式报错，不静默降级
        from myapp import project
        with self.assertRaises(ValueError):
            project.push_resource_approve(task_id=987654321)


if __name__ == '__main__':
    unittest.main()