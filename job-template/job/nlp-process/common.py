# -*- coding: utf-8 -*-
"""nlp-process 算子公共工具。

约定（对齐官方 05-任务模板/02-数据处理.md nlp-process 节）：
- 布尔参数一律字符串 true/false；
- 大模型走 OpenAI 兼容 /chat/completions，配置优先 CLI --api-url/--api-key/--model，
  未传回落环境变量 API_URL/API_KEY/MODEL；
- 输入可以是单个文件、目录（递归）、英文逗号分隔列表或 glob。
"""
import glob
import json
import os
import re
import sys

import requests


def str2bool(value):
    if isinstance(value, bool):
        return value
    if str(value).lower() in ('true', '1', 'yes', 'y'):
        return True
    if str(value).lower() in ('false', '0', 'no', 'n'):
        return False
    raise ValueError('布尔参数只接受 true/false，当前: %r' % (value,))


def bool_arg(value, key):
    """官方布尔参数是字符串 true/false；其余形态显式报错。"""
    v = str(value).strip().lower()
    if v not in ('true', 'false'):
        raise ValueError('%s 期望 true/false，当前: %r' % (key, value))
    return v == 'true'


def parse_range(spec, key):
    """`1-100000` / `1,100000` / `1;100000` / `1~100000` → (下界, 上界)。"""
    for sep in ('-', ',', ';', '~'):
        if sep in spec:
            parts = [p.strip() for p in spec.split(sep)]
            if len(parts) != 2 or not all(parts):
                raise ValueError('%s 期望 上界,下界 两段，当前: %r' % (key, spec))
            lo, hi = int(parts[0]), int(parts[1])
            if lo > hi:
                raise ValueError('%s 下界 %d 大于上界 %d' % (key, lo, hi))
            return lo, hi
    raise ValueError('%s 缺少分隔符（支持 -/,/;/~）: %r' % (key, spec))


def iter_input_files(input_spec, exts=None):
    """输入展开：文件 / 目录（递归）/ 逗号列表 / glob。空结果显式报错。"""
    paths = []
    for item in str(input_spec).split(','):
        item = item.strip()
        if not item:
            continue
        if os.path.isdir(item):
            for root, dirs, files in os.walk(item):
                dirs.sort()
                for name in sorted(files):
                    paths.append(os.path.join(root, name))
        elif os.path.isfile(item):
            paths.append(item)
        elif glob.has_magic(item):
            found = sorted(g for g in glob.glob(item) if os.path.isfile(g))
            if not found:
                raise ValueError('glob %s 未命中任何文件' % item)
            paths.extend(found)
        else:
            raise ValueError('输入路径不存在: %s' % item)
    if exts:
        exts = tuple(e if e.startswith('.') else '.' + e for e in exts)
        paths = [p for p in paths if p.lower().endswith(exts)]
    if not paths:
        raise ValueError('输入 %s 未展开出任何文件（支持扩展名 %s）'
                         % (input_spec, ','.join(exts) if exts else '任意'))
    return paths


def resolve_llm_config(api_url, api_key, model, llm_params):
    """LLM 配置：CLI 优先，回落环境变量；缺 API 地址/模型名显式报错（不静默）。"""
    api_url = (api_url or os.environ.get('API_URL') or '').strip()
    api_key = (api_key or os.environ.get('API_KEY') or '').strip()
    model = (model or os.environ.get('MODEL') or '').strip()
    if not api_url:
        raise ValueError('未配置大模型 API 地址：需 --api-url 或环境变量 API_URL'
                         '（OpenAI 兼容 /chat/completions 端点）')
    if not model:
        raise ValueError('未配置大模型模型名：需 --model 或环境变量 MODEL')
    if not re.search(r'/v\d+$', api_url.rstrip('/')):
        api_url = api_url.rstrip('/') + '/v1'
    params = {'temperature': 0.5, 'top_p': 0.9, 'max_tokens': 2048}
    if llm_params:
        try:
            extra = json.loads(llm_params)
        except json.JSONDecodeError as e:
            raise ValueError('--llm-params 不是合法 JSON: %s' % e)
        if not isinstance(extra, dict):
            raise ValueError('--llm-params 期望 JSON 对象，当前: %s' % type(extra).__name__)
        params.update(extra)
    return {'api_url': api_url.rstrip('/') + '/chat/completions',
            'api_key': api_key, 'model': model, 'params': params}


def chat_completion(config, messages, timeout=300):
    """OpenAI 兼容 /chat/completions 同步调用（requests 实现，返回首 choice 文本）。

    网络/HTTP 错误一律上抛（系统错误快速失败），不做静默重试兜底。
    """
    payload = dict(config['params'])
    payload['model'] = config['model']
    payload['messages'] = messages
    headers = {'Content-Type': 'application/json'}
    if config['api_key']:
        headers['Authorization'] = 'Bearer %s' % config['api_key']
    resp = requests.post(config['api_url'], json=payload, headers=headers, timeout=timeout)
    if resp.status_code != 200:
        raise RuntimeError('大模型调用失败 HTTP %d: %s' % (resp.status_code, resp.text[:500]))
    try:
        data = resp.json()
        content = data['choices'][0]['message']['content']
    except (KeyError, IndexError, ValueError) as e:
        raise RuntimeError('大模型响应缺 choices[0].message.content 字段: %s' % e)
    if not isinstance(content, str):
        raise RuntimeError('大模型响应 content 不是字符串: %r' % (content,))
    return content


def extract_json(text):
    """从大模型回复中抽取 JSON（对象或数组；容忍 ```json 围栏与前后说明文字）。"""
    text = text.strip()
    if text.startswith('```'):
        text = text.split('```', 2)[1]
        if text.startswith('json'):
            text = text[4:]
        text = text.strip()
    open_char = min((c for c in '{[' if c in text), default='')
    if not open_char:
        raise ValueError('大模型回复中未找到 JSON: %r' % text[:200])
    close_char = '}' if open_char == '{' else ']'
    depth = 0
    for i in range(text.index(open_char), len(text)):
        if text[i] == open_char:
            depth += 1
        elif text[i] == close_char:
            depth -= 1
            if depth == 0:
                return json.loads(text[text.index(open_char):i + 1])
    raise ValueError('大模型回复的 JSON 不闭合: %r' % text[:200])


def write_text(path, text):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def run_cli(main):
    """CLI 顶层：业务异常打印完整栈并显式非零退出（不吞异常）；argparse 的 SystemExit 原样透传。"""
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as e:
        import traceback
        traceback.print_exc()
        print('算子执行失败: %s' % e, file=sys.stderr)
        sys.exit(1)
