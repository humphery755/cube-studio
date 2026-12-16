"""表格文件读写与算子参数解析工具"""
import json
import os

import pandas as pd

TABLE_SUFFIXES = {'.csv', '.tsv', '.json', '.jsonl'}


def parse_input_list(values):
    """展开 --input 的多形态取值

    平台会把 list 型参数序列化成 JSON 数组字符串下发；也兼容逗号分隔与多次出现。
    """
    result = []
    for value in values or []:
        for line in str(value).split('\n'):
            line = line.strip()
            if not line:
                continue
            if line.startswith('['):
                try:
                    items = json.loads(line)
                except ValueError:
                    raise ValueError('输入参数不是合法的 JSON 数组: %s' % line)
                result.extend(str(item).strip() for item in items if str(item).strip())
            else:
                result.extend(piece.strip() for piece in line.split(',') if piece.strip())
    if not result:
        raise ValueError('输入文件列表为空')
    return result


def read_table(path):
    """按后缀读取表格文件"""
    suffix = os.path.splitext(path)[1].lower()
    if suffix == '.csv':
        return pd.read_csv(path)
    if suffix == '.tsv':
        return pd.read_csv(path, sep='\t')
    if suffix == '.json':
        return pd.read_json(path)
    if suffix == '.jsonl':
        return pd.read_json(path, lines=True)
    raise ValueError('不支持的表格文件后缀: %s' % path)


def write_table(df, path):
    """写出 CSV（utf-8，不带索引），自动创建父目录"""
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    df.to_csv(path, index=False, encoding='utf-8')


def resolve_columns(df, columns=None, numeric_only=False):
    """解析 --columns 类参数：空值取全部（或全部数值列），逗号/分号分隔，缺列报错"""
    if columns is None or not str(columns).strip():
        if numeric_only:
            return [c for c in df.columns
                    if pd.api.types.is_numeric_dtype(df[c]) and not pd.api.types.is_bool_dtype(df[c])]
        return list(df.columns)
    names = [c.strip() for c in str(columns).replace(';', ',').split(',') if c.strip()]
    missing = [c for c in names if c not in df.columns]
    if missing:
        raise ValueError('列不存在: %s（可用列: %s）' % (
            ','.join(map(str, missing)), ','.join(map(str, df.columns))))
    return names
