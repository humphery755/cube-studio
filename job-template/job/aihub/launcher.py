"""aihub-register 算子：把应用代码目录注册为 AIHub 应用（调平台接口写 aihub 表）。

流程：
1. 校验 --code_dir 下有 app.py，且目录名与应用名一致（文档命名约束）；
2. 读取应用生成的 info.json（python app.py info，或调试启动时自动生成）；
3. CLI 参数覆盖 info.json 同名字段，补全必填字段；
4. 把代码目录复制到平台 aihub 代码根（--dest_dir/<category>/<name>，共享卷挂载）/ 不挂载则跳过复制；
5. POST <HOST>/model_market/all/api/register 写入平台 aihub 表。
"""
import argparse
import json
import os
import re
import shutil
import sys

import requests

NAME_RE = re.compile(r'^[a-z0-9][a-z0-9-]{0,53}$')
REQUIRED_FIELDS = ('name', 'version', 'label', 'describe', 'field', 'scenes', 'pic', 'images')


def load_card(code_dir, overrides):
    """读取 info.json 并用 CLI 参数覆盖，返回 (card, name)。"""
    if not os.path.isdir(code_dir):
        raise ValueError('代码目录不存在: %s' % code_dir)
    app_file = os.path.join(code_dir, 'app.py')
    if not os.path.isfile(app_file):
        raise ValueError('代码目录缺少 app.py: %s' % code_dir)
    info_file = os.path.join(code_dir, 'info.json')
    if not os.path.isfile(info_file):
        raise ValueError('代码目录缺少 info.json（请先执行 python app.py info 生成）: %s' % info_file)
    with open(info_file, encoding='utf-8') as f:
        card = json.load(f)
    if not isinstance(card, dict):
        raise ValueError('info.json 必须是 JSON 对象: %s' % info_file)
    for key, value in (overrides or {}).items():
        if value not in (None, ''):
            card[key] = value
    dir_name = os.path.basename(os.path.normpath(code_dir))
    name = card.get('name') or dir_name
    if name != dir_name:
        raise ValueError('应用名 %s 必须与代码目录名 %s 一致（文档命名约束）' % (name, dir_name))
    if not NAME_RE.match(name):
        raise ValueError('应用名只允许小写字母/数字/中划线且不超过 54 字符: %s' % name)
    card['name'] = name
    card['uuid'] = card.get('uuid') or '%s-%s' % (name, card.get('version', ''))
    missing = [field for field in REQUIRED_FIELDS if not str(card.get(field, '') or '').strip()]
    if missing:
        raise ValueError('info.json/参数缺少必填字段: %s' % ','.join(missing))
    return card, name


def copy_code_dir(code_dir, dest_dir, category, name):
    """把应用代码复制到 aihub 代码根（<dest_dir>/<category>/<name>），供平台卡片判定可用性。"""
    target = os.path.join(dest_dir, category, name)
    if os.path.realpath(code_dir) == os.path.realpath(target):
        return target
    os.makedirs(target, exist_ok=True)
    for entry in os.listdir(code_dir):
        src = os.path.join(code_dir, entry)
        dst = os.path.join(target, entry)
        if os.path.isdir(src):
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dst)
    return target


def register(card, host, secret, timeout=(10, 300)):
    """调用平台 /register 接口写 aihub 表。"""
    url = '%s/model_market/all/api/register' % host.rstrip('/')
    response = requests.post(url, json=card, headers={'Authorization': secret,
                                                      'Content-Type': 'application/json'},
                             timeout=timeout)
    if response.status_code >= 400:
        raise RuntimeError('注册失败 HTTP %s: %s' % (response.status_code, response.text[:500]))
    body = response.json()
    if body.get('status') not in (0, None):
        raise RuntimeError('注册失败: %s' % body.get('message'))
    return body.get('result') or {}


def main(argv=None):
    parser = argparse.ArgumentParser('aihub-register')
    parser.add_argument('--name', default='')
    parser.add_argument('--version', default='')
    parser.add_argument('--label', default='')
    parser.add_argument('--describe', default='')
    parser.add_argument('--code_dir', required=True)
    parser.add_argument('--field', default='')
    parser.add_argument('--scenes', default='')
    parser.add_argument('--pic', default='')
    parser.add_argument('--images', default='')
    parser.add_argument('--doc', default='')
    parser.add_argument('--hot', default='')
    parser.add_argument('--price', default='')
    parser.add_argument('--source', default='')
    parser.add_argument('--category', default='deep-learning')
    parser.add_argument('--dest_dir', default=os.getenv('AIHUB_CODE_DIR', ''))
    args = parser.parse_args(argv)

    host = os.getenv('HOST', os.getenv('KFJ_MODEL_REPO_API_URL', 'http://kubeflow-dashboard.infra'))
    secret = os.getenv('SECRET', os.getenv('KFJ_CREATOR', 'admin'))

    overrides = {key: getattr(args, key) for key in
                 ('name', 'version', 'label', 'describe', 'field', 'scenes', 'pic', 'images',
                  'doc', 'hot', 'price', 'source')}
    try:
        card, name = load_card(args.code_dir, overrides)
        if args.dest_dir:
            target = copy_code_dir(args.code_dir, args.dest_dir, args.category, name)
            print('应用代码已复制到: %s' % target)
        result = register(card, host, secret)
        print('AIHub 应用注册成功: %s' % json.dumps(result, ensure_ascii=False))
        return 0
    except Exception as e:
        print('AIHub 应用注册失败: %s' % e, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
