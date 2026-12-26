"""chat 会话历史操作视图方法（M8）。

平台会话历史在 Redis（`chat_<session_id>`，元素为 (query, answer) 列表）；
修改问题=截断到问题处重发、答案重试=截掉末条回答重发，两场景共用 truncate 一个接口。
sync_chatlog=true 时把被截掉的 (query, answer) 对应的 ChatLog 行一并删除
（按当前用户 + 场景 + 问答内容匹配，不跨用户删除）。
"""
import json
import logging

from myapp.utils.celery import session_scope

SESSION_PREFIX = 'chat_'
# 业务降级文案：会话不存在或已过期（Redis timeout 到期）
SESSION_NOT_FOUND_MESSAGE = '会话不存在或已过期，无可截断的历史'


class TruncateResult:
    """truncate 计算结果：kept/removed 条数与被删的 ChatLog id 列表。"""

    def __init__(self, kept, removed, deleted_chatlog_ids, message='success'):
        self.kept = kept
        self.removed = removed
        self.deleted_chatlog_ids = deleted_chatlog_ids
        self.message = message

    def to_dict(self):
        return {
            'kept': self.kept,
            'removed': self.removed,
            'deleted_chatlog_ids': self.deleted_chatlog_ids,
            'message': self.message,
        }


def parse_keep(args):
    """解析并校验 keep：缺失/非整数/负数返回 None（由调用方转 400 显式报错）。"""
    if not isinstance(args, dict):
        return None
    keep = args.get('keep')
    if isinstance(keep, bool) or not isinstance(keep, int):
        # 字符串数字也接受（前端可能传 "3"）
        if isinstance(keep, str) and keep.isdigit():
            keep = int(keep)
        else:
            return None
    if keep < 0:
        return None
    return keep


def compute_truncate(history, keep):
    """纯函数：返回 (kept_list, removed_list)。keep 超长时 removed 为空。"""
    if history is None:
        return [], []
    kept = history[:keep]
    removed = history[keep:]
    return kept, removed


def delete_chatlog_rows(username, chat_id, removed):
    """删除与被截掉条目匹配的 ChatLog 行（限定用户，提供场景 id 时再限定场景，防跨用户误删）。

    行不存在（并发清理）属业务降级，不计入失败。
    """
    if not removed:
        return []
    from myapp.models.model_chat import ChatLog
    from myapp import db
    deleted_ids = []
    try:
        for query_text, answer_text in removed:
            query_builder = db.session.query(ChatLog).filter_by(
                username=str(username),
                query=query_text,
            )
            if chat_id is not None:
                query_builder = query_builder.filter_by(chat_id=chat_id)
            for row in query_builder.all():
                deleted_ids.append(row.id)
                db.session.delete(row)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logging.error('truncate 同步删除 ChatLog 失败: %s', e, exc_info=True)
        raise
    return deleted_ids


class ChatSessionMixin:
    def truncate_session_history(self, session_id, keep, sync_chatlog=False, chat_id=None, username=None):
        """截断 Redis 会话历史至前 keep 条；sync_chatlog 时同步删对应 ChatLog 行。

        返回 TruncateResult；session 不存在返回 message 为业务降级文案的结果（kept=removed=0）。
        """
        from myapp import cache
        key = SESSION_PREFIX + session_id
        history = cache.get(key)
        if not history:
            return TruncateResult(0, 0, [], SESSION_NOT_FOUND_MESSAGE)
        kept, removed = compute_truncate(history, keep)
        cache.set(key, kept, timeout=300)  # 与既有会话写入的 timeout 口径一致
        deleted_ids = []
        if sync_chatlog and removed:
            deleted_ids = delete_chatlog_rows(username, chat_id, removed)
        return TruncateResult(len(kept), len(removed), deleted_ids)