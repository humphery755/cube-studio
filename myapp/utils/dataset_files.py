"""数据集样本文件的上传、定位、读取与表格探索工具。

纯函数模块：不依赖 Flask/数据库，static 根目录由调用方传入，便于独立测试。
"""

import os
import re

import pandas as pd
from werkzeug.utils import secure_filename

# 上传样本文件的合法后缀白名单。上传目录经 /static 对外可服务，
# 不收 html/svg 等可执行或可脚本化后缀，防止存储型 XSS。
ALLOWED_UPLOAD_SUFFIXES = {
    'png', 'jpg', 'jpeg', 'txt', 'csv', 'tsv', 'json', 'jsonl', 'wav', 'mp3', 'mp4', 'zip', 'gz',
}

# 可作为表格读取的文件后缀
TABLE_SUFFIXES = {'.csv', '.tsv', '.json', '.jsonl'}

# 数据集登记路径里集群存储中心的前缀；static 目录下有同名符号链接指向集群数据目录
KUBEFLOW_PREFIX = '/data/k8s/kubeflow/'

_USERNAME_RE = re.compile(r'^[A-Za-z0-9_.-]+$')
_UPLOAD_CHUNK = 1024 * 1024


class DatasetFileError(ValueError):
    """样本文件校验失败（文件名、后缀或用户名不合法）"""


class DatasetFileTooLarge(Exception):
    """上传文件超过大小上限"""


def _allowed_real_roots(static_root):
    """越界检查的基准：static 根目录及其下的数据符号链接（mnt/global/dataset 等）的真实路径"""
    roots = [os.path.realpath(static_root)]
    try:
        children = os.listdir(static_root)
    except OSError:
        children = []
    for child in children:
        candidate = os.path.join(static_root, child)
        if os.path.islink(candidate) or os.path.isdir(candidate):
            roots.append(os.path.realpath(candidate))
    return roots


def resolve_local_path(virtual_path, static_root):
    """把数据集登记的容器内路径映射为平台本地路径

    /mnt/x                 -> <static_root>/mnt/x
    /data/k8s/kubeflow/<x> -> <static_root>/<x>   （static/global、static/dataset 符号链接）
    其它前缀拒绝；realpath 后必须落在 static 根或其数据符号链接之内（防 .. 穿越/任意文件读取）。
    """
    path = (virtual_path or '').strip()
    if path.startswith('/mnt/'):
        local = os.path.join(static_root, path.lstrip('/'))
    elif path.startswith(KUBEFLOW_PREFIX):
        local = os.path.join(static_root, path[len(KUBEFLOW_PREFIX):])
    else:
        raise DatasetFileError('数据集路径只支持 /mnt/ 与 /data/k8s/kubeflow/ 前缀: %s' % path)
    real = os.path.realpath(local)
    if not any(real == root or real.startswith(root + os.sep) for root in _allowed_real_roots(static_root)):
        raise DatasetFileError('路径越界（不允许访问工作区之外的位置）: %s' % path)
    return local


def find_table_file(path_text, static_root):
    """在数据集登记的多行路径里找第一个可读表格文件

    目录按平台既有约定取 data.csv。返回 (虚拟路径, 本地路径)，找不到返回 None。
    """
    for line in (path_text or '').split('\n'):
        virtual = line.strip()
        if not virtual:
            continue
        local = resolve_local_path(virtual, static_root)
        if not os.path.exists(local):
            continue
        if os.path.isdir(local):
            candidate = os.path.join(local, 'data.csv')
            if os.path.exists(candidate):
                return virtual.rstrip('/') + '/data.csv', candidate
        elif os.path.splitext(local)[1].lower() in TABLE_SUFFIXES:
            return virtual, local
    return None


def read_table(local_path, nrows=None):
    """按后缀读取表格文件。nrows 仅对 csv/tsv 生效（json/jsonl 需整读）"""
    suffix = os.path.splitext(local_path)[1].lower()
    if suffix == '.csv':
        return pd.read_csv(local_path, nrows=nrows)
    if suffix == '.tsv':
        return pd.read_csv(local_path, sep='\t', nrows=nrows)
    if suffix == '.json':
        return pd.read_json(local_path)
    if suffix == '.jsonl':
        return pd.read_json(local_path, lines=True)
    raise ValueError('不支持的表格文件后缀: %s' % local_path)


def _num_or_none(value):
    value = float(value)
    return None if pd.isna(value) else value


def _to_plain(value):
    """把 numpy 标量归一化为可 json 序列化的 python 值"""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if pd.isna(value):
        return None
    if isinstance(value, bool):
        return value
    if hasattr(value, 'item'):
        return value.item()
    return value if isinstance(value, (int, float)) else str(value)


def profile_dataframe(df):
    """逐列统计：类型、缺失、唯一值数；数值列给分位统计，类别列给高频取值"""
    total = len(df)
    result = []
    for col in df.columns:
        series = df[col]
        missing = int(series.isna().sum())
        desc = {
            'name': str(col),
            'dtype': str(series.dtype),
            'non_null': total - missing,
            'missing': missing,
            'missing_rate': (missing / total) if total else 0.0,
            'nunique': int(series.nunique(dropna=True)),
            'stats': None,
            'top_values': None,
        }
        if pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
            stats = series.describe()
            desc['stats'] = {
                'min': _num_or_none(stats['min']),
                'max': _num_or_none(stats['max']),
                'mean': _num_or_none(stats['mean']),
                'median': _num_or_none(stats['50%']),
                'q25': _num_or_none(stats['25%']),
                'q75': _num_or_none(stats['75%']),
                'std': _num_or_none(stats['std']),
            }
        else:
            top = series.value_counts(dropna=True).head(5)
            desc['top_values'] = [{'value': _to_plain(value), 'count': int(count)} for value, count in top.items()]
        result.append(desc)
    return result


def preview_rows(df, rows, cell_limit=200):
    """取前 rows 行构造预览结构；超长单元格截断并记入 truncated_cells"""
    head = df.head(rows)
    data = []
    for idx, row in head.iterrows():
        cells = {}
        truncated = []
        for col in head.columns:
            value = _to_plain(row[col])
            if value is None:
                value = ''
            if isinstance(value, str) and len(value) > cell_limit:
                value = value[:cell_limit]
                truncated.append(str(col))
            cells[str(col)] = value
        data.append({
            'row_idx': int(idx) if isinstance(idx, int) else str(idx),
            'row': cells,
            'truncated_cells': truncated,
        })
    return {'rows': data}


def clean_upload_filename(filename):
    """清洗上传文件名并校验后缀白名单

    后缀白名单按原始文件名判定（防 html/svg 等混入）；纯非 ascii 文件名会被
    werkzeug 清洗为空，此时保留后缀重命名为 file.<后缀>。
    """
    if not filename:
        raise DatasetFileError('文件名为空')
    suffix = os.path.splitext(filename)[1].lower().lstrip('.')
    if suffix not in ALLOWED_UPLOAD_SUFFIXES:
        raise DatasetFileError('不支持的文件后缀: %s（支持 %s）' % (
            filename, ','.join(sorted(ALLOWED_UPLOAD_SUFFIXES))))
    cleaned = secure_filename(filename)
    if not os.path.splitext(cleaned)[1]:
        cleaned = 'file.' + suffix
    return cleaned


def build_upload_target(username, filename, static_root, now):
    """生成上传落盘位置：/mnt/<用户>/dataset-upload/<时间戳>_<filename>

    返回 (虚拟路径, 本地路径)。时间戳前缀避免同名覆盖。
    """
    if not username or not _USERNAME_RE.match(username):
        raise DatasetFileError('非法用户名: %s' % username)
    timestamped = now.strftime('%Y%m%d%H%M%S') + '_' + filename
    virtual = '/mnt/%s/dataset-upload/%s' % (username, timestamped)
    return virtual, resolve_local_path(virtual, static_root)


def save_upload_stream(stream, local_path, max_bytes):
    """分块写入上传流；超过 max_bytes 时删除半成品并抛 DatasetFileTooLarge"""
    os.makedirs(os.path.dirname(local_path), exist_ok=True)
    written = 0
    try:
        with open(local_path, 'wb') as out:
            while True:
                chunk = stream.read(_UPLOAD_CHUNK)
                if not chunk:
                    break
                written += len(chunk)
                if written > max_bytes:
                    raise DatasetFileTooLarge('文件超过大小上限 %d 字节' % max_bytes)
                out.write(chunk)
    except DatasetFileTooLarge:
        if os.path.exists(local_path):
            os.remove(local_path)
        raise
    return written
