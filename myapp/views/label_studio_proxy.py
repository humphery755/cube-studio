"""DOC-17：Label Studio LLM 预标注代理后端。

承接 Label Studio 的 ML backend 预标注请求，调 OpenAI 兼容 LLM 生成单选标注：
- GET  /proxy/labelstudio/<field>/<model_type>/health：注册探活（LS 探活超时 1 秒，只报后端存活）
- POST /proxy/labelstudio/<field>/<model_type>/setup：注册握手桩
- POST /proxy/labelstudio/<field>/<model_type>/predict：预标注（{tasks, label_config}）

错误语义：LLM 配置缺失→500 明确消息；LLM 不可达→5xx（系统错误不假应答）；
LLM 输出不在候选标签内→该任务 result 空数组（业务空预测，非假成功）。
"""
import logging
import os
import xml.etree.ElementTree as ET

import requests
from flask import jsonify, request

from myapp import app

config = app.config


def _llm_conf():
    """LLM 配置优先 app.config（测试注入），回落环境变量（运行时注入——
    config.py 尚无 LLM 键，WIP 落库后应归位到 config.py 统一承载）。"""
    return (config.get('LLM_BASE_URL') or os.getenv('LLM_BASE_URL', ''),
            config.get('LLM_API_KEY') or os.getenv('LLM_API_KEY', ''),
            config.get('LLM_MODEL') or os.getenv('LLM_MODEL', ''))


def parse_label_config(label_config):
    """解析 Choices 控件：返回 (from_name, to_name, [候选标签])。缺 Choices 抛 ValueError。"""
    root = ET.fromstring(label_config)
    choices_el = root.find('.//Choices')
    if choices_el is None:
        raise ValueError('label_config 缺少 Choices 控件，无法生成预标注')
    values = [c.get('value') for c in choices_el.findall('.//Choice') if c.get('value')]
    if not values:
        raise ValueError('label_config 的 Choices 无候选标签')
    return choices_el.get('name'), choices_el.get('toName'), values


@app.route('/proxy/labelstudio/<field>/<model_type>/health', methods=['GET'])
def ls_proxy_health(field, model_type):
    # LS 注册流程强制先 health 后 setup；探活语义是后端存活，不探测 LLM
    return jsonify({'status': 'UP'})


@app.route('/proxy/labelstudio/<field>/<model_type>/setup', methods=['POST'])
def ls_proxy_setup(field, model_type):
    # 注册握手桩：接受 {project, schema, hostname, ...} 即应答
    return jsonify({})


def _predict_one(text, from_name, to_name, choices):
    """单任务预测：LLM 单选映射到候选标签；非法输出返回空 result（非假成功）。"""
    prompt = '你是文本分类器。只允许从以下候选标签中选一个，直接输出标签本身，不要输出其他内容。\n候选标签：%s\n文本：%s' % (
        '|'.join(choices), text)
    base_url, api_key, model = _llm_conf()
    resp = requests.post(
        '%s/chat/completions' % base_url.rstrip('/'),
        headers={'Authorization': 'Bearer %s' % api_key},
        json={'model': model, 'messages': [
            {'role': 'user', 'content': prompt}]},
        timeout=60)
    if resp.status_code // 100 != 2:
        raise RuntimeError('LLM 响应异常: HTTP %s %s' % (resp.status_code, resp.text[:200]))
    content = resp.json()['choices'][0]['message']['content'].strip()
    if content not in choices:
        return []
    return [{'from_name': from_name, 'to_name': to_name, 'type': 'choices',
             'value': {'choices': [content]}}]


@app.route('/proxy/labelstudio/<field>/<model_type>/predict', methods=['POST'])
def ls_proxy_predict(field, model_type):
    data = request.get_json(silent=True) or {}
    tasks = data.get('tasks', [])
    label_config = data.get('label_config', '')
    # 单请求任务上限：防无上限 LLM 计费通道（裸端点可被内网任意触达）
    if len(tasks) > 64:
        return jsonify({'err_msg': '单次预标注任务数超过上限 64（当前 %d），请分批提交' % len(tasks)}), 400
    # 访问审计：任务数+字段名（费用溯源）
    logging.info('ls-proxy predict: field=%s model=%s tasks=%d', field, model_type, len(tasks))
    if not (_llm_conf()[0] and _llm_conf()[1]):
        # 配置缺失属系统错误：显式 500，不静默空应答（铁律 11）
        return jsonify({'err_msg': 'LLM 未配置（LLM_BASE_URL/LLM_API_KEY），无法预标注'}), 500
    try:
        from_name, to_name, choices = parse_label_config(label_config)
    except ValueError as e:
        return jsonify({'err_msg': str(e)}), 400
    results = []
    for task in tasks:
        text = (task.get('data') or {}).get(field)
        if not text:
            results.append({'model_version': 'llm-proxy', 'result': []})
            continue
        try:
            result = _predict_one(text, from_name, to_name, choices)
        except (requests.ConnectionError, requests.Timeout) as e:
            logging.error('LLM 不可达: %s', e)
            return jsonify({'err_msg': 'LLM 不可达: %s' % e}), 502
        except (RuntimeError, KeyError, ValueError) as e:
            # LLM 响应结构异常属系统错误：整批 5xx，不做部分降级（预测对 LS 是原子的）
            logging.error('LLM 调用失败: %s', e)
            return jsonify({'err_msg': 'LLM 调用失败: %s' % e}), 502
        results.append({'model_version': 'llm-proxy', 'result': result})
    # LS ML backend 契约：响应必须是 dict 带 results（ml/models.py 拒收裸数组并静默空预测）
    return jsonify({'results': results})
