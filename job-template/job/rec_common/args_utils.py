"""纯标准库参数解析工具，不依赖任何第三方库。"""
import json


def parse_int_list(raw, name):
    """解析逗号分隔的正整数列表，如 '128,64' -> [128, 64]。"""
    if raw is None or str(raw).strip() == '':
        raise ValueError('%s 不能为空，必须为逗号分隔的正整数' % name)
    values = []
    for part in str(raw).split(','):
        token = part.strip()
        if not token:
            raise ValueError('%s 存在空项: %r' % (name, raw))
        try:
            value = int(token)
        except ValueError as exc:
            raise ValueError('%s 必须为逗号分隔的正整数: %r' % (name, raw)) from exc
        if value <= 0:
            raise ValueError('%s 的每一项必须为正整数: %r' % (name, raw))
        values.append(value)
    return values


def parse_str_list(raw):
    """解析逗号分隔字符串列表，空串返回空列表。"""
    if raw is None:
        return []
    return [part.strip() for part in str(raw).split(',') if part.strip()]


def _history_token(value, raw):
    if isinstance(value, bool) or value is None or isinstance(value, (list, dict)):
        raise ValueError('历史序列元素必须为标量 id: %r' % raw)
    if isinstance(value, float):
        if not value.is_integer():
            raise ValueError('历史序列元素必须为整数或字符串 id: %r' % raw)
        return str(int(value))
    if isinstance(value, (int, str)):
        token = str(value).strip()
        if not token:
            raise ValueError('历史序列存在空元素: %r' % raw)
        return token
    raise ValueError('历史序列元素必须为整数或字符串 id: %r' % raw)


def parse_history(raw):
    """解析历史行为序列：支持 JSON 数组、竖线分隔、逗号分隔；返回字符串 id 列表。"""
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        return [_history_token(value, raw) for value in raw]
    text = str(raw).strip()
    if not text or text.lower() in ('nan', 'none', 'null', '[]'):
        return []
    if text.startswith('['):
        try:
            parsed = json.loads(text)
        except ValueError as exc:
            raise ValueError('历史序列不是合法 JSON 数组: %r' % raw) from exc
        if not isinstance(parsed, list):
            raise ValueError('历史序列必须是数组: %r' % raw)
        return [_history_token(value, raw) for value in parsed]
    separator = '|' if '|' in text else ','
    return [part.strip() for part in text.split(separator) if part.strip()]


def split_evenly_ref(names, parts):
    """把名字列表按顺序尽量均匀切成 parts 份（用于 ESMM 缺省 user/item 特征切分）。"""
    if parts <= 0:
        raise ValueError('切分份数必须为正整数')
    if len(names) < parts:
        raise ValueError('特征列数 %d 不足以切成 %d 份' % (len(names), parts))
    base, extra = divmod(len(names), parts)
    result, start = [], 0
    for index in range(parts):
        size = base + (1 if index < extra else 0)
        result.append(list(names[start:start + size]))
        start += size
    return result
