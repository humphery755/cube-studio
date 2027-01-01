"""结果算子：告警记录（写入 run 目录 alerts.jsonl，供平台运行实例告警接口读取）。"""


def result_alert(ctx, upstream, level='info', message='', user='', task_id='', **params):
    if level not in ('info', 'warn', 'warning', 'error'):
        raise ValueError('result_alert 不支持的 level: %r' % level)
    if not message:
        raise ValueError('result_alert 缺少 message 参数')
    ctx.alert(level, message, user=user, task_id=task_id)
    return {'level': level, 'message': message, 'user': user, 'alerted': True}
