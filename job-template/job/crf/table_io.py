"""表格文件读写与列解析工具"""
import json
import os

import pandas as pd

TABLE_SUFFIXES = {'.csv', '.tsv', '.json', '.jsonl'}


def read_table(path):
    """按后缀读取表格文件；路径为空或文件不存在时显式报错"""
    if not path:
        raise ValueError('文件路径为空')
    if not os.path.isfile(path):
        raise FileNotFoundError('文件不存在: %s' % path)
    suffix = os.path.splitext(path)[1].lower()
    if suffix == '.csv':
        return pd.read_csv(path)
    if suffix == '.tsv':
        return pd.read_csv(path, sep='\t')
    if suffix == '.json':
        return pd.read_json(path)
    if suffix == '.jsonl':
        return pd.read_json(path, lines=True)
    raise ValueError('不支持的表格文件后缀: %s（支持 %s）' % (path, ','.join(sorted(TABLE_SUFFIXES))))


def write_table(df, path):
    """写出 CSV（utf-8，不带索引），自动创建父目录"""
    if not path:
        raise ValueError('输出路径为空')
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    df.to_csv(path, index=False, encoding='utf-8')


def write_json(obj, path):
    """写出 JSON（utf-8），自动创建父目录"""
    if not path:
        raise ValueError('JSON 输出路径为空')
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def ensure_parent(path):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)


def resolve_columns(df, columns=None, numeric_only=False):
    """解析特征列参数：空值取全部（或全部数值列），逗号/分号分隔，缺列报错"""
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


def require_json_object(raw, name='--model_params'):
    """解析 JSON 对象型参数；空值返回 {}，非法 JSON 或非对象显式报错"""
    if raw is None or not str(raw).strip():
        return {}
    try:
        value = json.loads(raw)
    except ValueError as e:
        raise ValueError('%s 不是合法 JSON: %s' % (name, e)) from e
    if not isinstance(value, dict):
        raise ValueError('%s 必须是 JSON 对象' % name)
    return value
