"""Phase 1 LLM 档集成验证脚本。

在应用上下文 + test_request_context 内直接调用视图方法（同一函数体即真实调用链），覆盖：
图文音未配置的明确报错（非 500）、openai 不可达的失败返回、ChatLog 终态落库（无 created 悬挂行）、
问答记录视图的反馈与按用户过滤。
运行方式：bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/phase1_chat_check.py'
"""
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from phase1_env import ensure_mysql_service

ensure_mysql_service()

from flask import Response, g

from myapp import app, db
from myapp.models.model_chat import Chat, ChatLog
from myapp.security import MyUser
from myapp.views.view_chat import Chat_View_Api
from myapp.views.view_chatlog import ChatLog_Filter, ChatLog_ModelView_Api

results = []
TEST_CHAT_MM = 'phase1-mm'
TEST_CHAT_OAI = 'phase1-oai'


def check(name, fn):
    try:
        fn()
        results.append((name, 'PASS', ''))
    except AssertionError as e:
        results.append((name, 'FAIL', str(e)))
    except Exception:
        results.append((name, 'ERROR', traceback.format_exc()))


def upsert_chat(name, service_type, service_config):
    chat = db.session.query(Chat).filter_by(name=name).first()
    if not chat:
        chat = Chat(name=name, label=name, service_type=service_type, service_config=service_config,
                    prompt='{{query}}', session_num='0', owner='*')
        db.session.add(chat)
    else:
        chat.service_type = service_type
        chat.service_config = service_config
    db.session.commit()
    return chat


def fresh_log_ids(chat):
    db.session.rollback()
    db.session.expire_all()
    return {log.id for log in db.session.query(ChatLog).filter_by(chat_id=chat.id).all()}


def call_chat(view, name, args):
    with app.test_request_context('/aitalk_modelview/api/chat/%s' % name, method='POST', json=args):
        g.user = db.session.query(MyUser).filter_by(username='admin').first()
        return view.chat(name, args=args)


def scenario_mm_asr_not_configured():
    view = Chat_View_Api()
    chat = upsert_chat(TEST_CHAT_MM, '图文音', '{}')
    before = fresh_log_ids(chat)
    res = call_chat(view, TEST_CHAT_MM, {'search_audio': 'data:audio/wav;base64,QUJD', 'search_text': ''})
    assert isinstance(res, dict), type(res)
    assert res['status'] == 1, res
    assert '未配置 asr' in res['message'], res['message']
    assert '未配置 asr' in res['result'][0]['text'], res['result'][0]
    log = assert_logs_finalized(chat, before)
    assert '未配置 asr' in ((log.err_msg or '') + (log.answer or '')), (log.err_msg or '')[:200]


def scenario_mm_image_not_configured():
    view = Chat_View_Api()
    chat = upsert_chat(TEST_CHAT_MM, '图文音', '{}')
    before = fresh_log_ids(chat)
    res = call_chat(view, TEST_CHAT_MM, {
        'search_image': 'data:image/png;base64,QUJD', 'search_text': '这是什么'})
    assert res['status'] == 1, res
    assert '未配置 image_to_text' in res['message'], res['message']
    assert_logs_finalized(chat, before)


def scenario_openai_unreachable():
    view = Chat_View_Api()
    chat = upsert_chat(TEST_CHAT_OAI, 'openai',
                       '{"llm_url": "http://127.0.0.1:1/v1/", "stream": "false", "llm_data": {"model": "gpt-test"}}')
    before = fresh_log_ids(chat)
    res = call_chat(view, TEST_CHAT_OAI, {'search_text': '你好'})
    assert isinstance(res, dict), type(res)
    assert res['status'] == 1, res
    # 失败文本可能来自 chatgpt 的非 200 分支（请求{url}失败）或异常分支（模型服务调用失败），都算明确失败
    assert '失败' in res['result'][0]['text'], res['result'][0]
    log = assert_logs_finalized(chat, before, require_query=True)
    assert '失败' in ((log.err_msg or '') + (log.answer or '')), (log.err_msg or '')[:100]


def scenario_openai_stream_unreachable():
    # issue #4：流式链路在连接类系统错误下必须快速返回失败块（finish:true），
    # 否则前端一直「思考中」；且不因连接错误做无意义重试无限等待
    from myapp.views import view_chat as vc
    view = Chat_View_Api()
    chat = upsert_chat('phase1-stream', 'openai',
                       '{"llm_url": "http://127.0.0.1:1/v1/", "stream": "true", "llm_data": {"model": "gpt-test"}}')
    before = fresh_log_ids(chat)
    original_post = vc.requests.post

    def boom(*args, **kwargs):
        raise vc.requests.exceptions.ConnectionError('llm 服务不可达')

    vc.requests.post = boom
    try:
        resp = call_chat(view, 'phase1-stream', {'search_text': '你好', 'stream': 'true'})
    finally:
        vc.requests.post = original_post
    assert isinstance(resp, Response), type(resp)
    body = resp.get_data(as_text=True)
    assert '模型服务接口访问失败' in body, body
    assert '"finish": true' in body, body
    # 失败分支落终态：answer_status=失败（err_msg 即连接错误，不强制含「失败」字样）
    log = assert_logs_finalized(chat, before, require_query=True)
    assert log.answer_status == '失败', log.answer_status


def assert_logs_finalized(chat, before, require_query=False):
    """每次调用新增 1 行 ChatLog，且全部写成终态（成功/失败），无 created 悬挂行"""
    after = fresh_log_ids(chat)
    new_ids = after - before
    assert len(new_ids) == 1, '应恰好新增 1 行，实际新增 %s' % new_ids
    log = db.session.query(ChatLog).filter_by(id=list(new_ids)[0]).first()
    assert log.answer_status in ('成功', '失败'), 'answer_status=%r（未终态）' % log.answer_status
    if require_query:
        assert log.query, '问题应已落库'
    assert log.answer or (log.err_msg or ''), '失败行应有 err_msg 或 answer'
    return log


def scenario_feedback_and_filter(log):
    view = ChatLog_ModelView_Api()
    with app.test_request_context('/chatlog_modelview/api/feedback/%d' % log.id, method='POST',
                                  json={'manual_feedback': '回答有帮助'}):
        g.user = db.session.query(MyUser).filter_by(username='admin').first()
        res = view.feedback(str(log.id))
    assert res.status_code == 200, res.status
    db.session.expire(log)
    assert log.manual_feedback == '回答有帮助', log.manual_feedback

    # 普通用户看不到 admin 的记录（ChatLog_Filter 生效）
    other = db.session.query(MyUser).filter(MyUser.username != 'admin').first()
    if not other:
        results.append(('（无第二个用户可测过滤，跳过）', 'PASS', ''))
        return
    with app.test_request_context('/chatlog_modelview/api/', method='GET'):
        g.user = other
        # BaseFilter 构造必需 (column_name, datamodel)；此前无参实例化会 TypeError
        visible = {row.id for row in
                   ChatLog_Filter('id', ChatLog_ModelView_Api.datamodel).apply(db.session.query(ChatLog), 'filter').all()}
        assert log.id not in visible, 'admin 的记录不应出现在 %s 的结果里' % other.username


def cleanup():
    db.session.rollback()
    for name in (TEST_CHAT_MM, TEST_CHAT_OAI, 'phase1-bad', 'phase1-stream'):
        chat = db.session.query(Chat).filter_by(name=name).first()
        if chat:
            db.session.query(ChatLog).filter_by(chat_id=chat.id).delete()
            db.session.delete(chat)
    db.session.commit()


def scenario_bad_service_config():
    view = Chat_View_Api()
    chat = upsert_chat('phase1-bad', 'openai', '{bad json')
    before = fresh_log_ids(chat)
    res = call_chat(view, 'phase1-bad', {'search_text': '你好'})
    assert hasattr(res, 'get_json'), type(res)  # jsonify 响应而非 dict/异常
    body = res.get_json()
    assert body['status'] == 1, body
    assert '非法 JSON' in body['message'], body['message']
    # 前置校验在落库之前，不留任何行（也没有悬挂行）
    after = fresh_log_ids(chat)
    assert after == before, '不应产生问答记录，新增 %s' % (after - before)


def scenario_mm_chatgpt_raise():
    view = Chat_View_Api()
    chat = upsert_chat(TEST_CHAT_MM, '图文音', '{}')
    before = fresh_log_ids(chat)

    def broken_chatgpt(*args, **kwargs):
        raise ConnectionError('llm 服务不可达')

    original = Chat_View_Api.chatgpt
    Chat_View_Api.chatgpt = broken_chatgpt
    try:
        res = call_chat(view, TEST_CHAT_MM, {'search_text': '你好'})
    finally:
        Chat_View_Api.chatgpt = original
    assert isinstance(res, dict), type(res)
    assert res['status'] == 1, res
    assert '模型服务调用失败' in res['result'][0]['text'], res['result'][0]
    log = assert_logs_finalized(chat, before)
    assert '模型服务调用失败' in ((log.err_msg or '') + (log.answer or ''))


def main():
    with app.app_context():
        check('图文音未配置 asr → 明确报错 + ChatLog 终态', scenario_mm_asr_not_configured)
        check('图文音未配置 image_to_text → 明确报错 + ChatLog 终态', scenario_mm_image_not_configured)
        check('openai 不可达 → 失败文本（非 500）+ ChatLog 终态', scenario_openai_unreachable)
        check('openai 流式不可达 → 失败块收尾 + ChatLog 终态（issue #4）', scenario_openai_stream_unreachable)
        check('service_config 非法 JSON → 前置失败且不落库', scenario_bad_service_config)
        check('图文音 chatgpt 抛异常 → 失败文本 + ChatLog 终态', scenario_mm_chatgpt_raise)

        db.session.rollback()
        db.session.expire_all()
        latest = db.session.query(ChatLog).order_by(ChatLog.id.desc()).first()
        if latest:
            check('问答记录反馈写入 + 按用户过滤', lambda: scenario_feedback_and_filter(latest))
        cleanup()
    failed = [r for r in results if r[1] != 'PASS']
    for name, status, detail in results:
        print('%s  %s' % (status, name))
        if detail:
            print('      %s' % detail[:600])
    print('\n结果: %d 通过 / %d 失败' % (len(results) - len(failed), len(failed)))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
