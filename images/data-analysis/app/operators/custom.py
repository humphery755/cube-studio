"""自定义算子：执行用户提供的 Python 代码片段，脚本须在命名空间定义 result 变量。"""


def custom_python(ctx, upstream, code='', **params):
    if not code or not str(code).strip():
        raise ValueError('custom_python 缺少 code 参数')
    env = {
        'upstream': upstream,
        'ctx': ctx,
        'params': params,
    }
    exec(compile(code, '<custom_python>', 'exec'), env)
    if 'result' not in env:
        raise RuntimeError('custom_python 脚本未定义 result 变量')
    return env['result']
