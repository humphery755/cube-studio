"""文件读写与目录工具（仅标准库）。"""
import json
import os


def ensure_dir(path):
    if path:
        os.makedirs(path, exist_ok=True)


def write_json(path, payload):
    parent = os.path.dirname(os.path.abspath(path))
    ensure_dir(parent)
    with open(path, 'w', encoding='utf-8') as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)


def read_json(path):
    if not os.path.isfile(path):
        raise FileNotFoundError('缺少文件: %s' % path)
    with open(path, encoding='utf-8') as handle:
        return json.load(handle)


def require_dataset(path, mode):
    if not path:
        raise ValueError('%s 模式必须提供 --dataset_path' % mode)
    if not os.path.isfile(path):
        raise FileNotFoundError('%s 模式的数据集不存在: %s' % (mode, path))
    return path
