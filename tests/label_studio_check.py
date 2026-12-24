"""D9 Label Studio 对接集成验收：真实实例往返 + LLM 预标注（直连与端到端分级）。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/label_studio_check.py'
场景 3（端到端注册 ML backend）受实例 ML_BLOCK_LOCAL_IP 配置影响：127.0.0.1 预期被拒，
换宿主局域网 IP 重试，仍拒则 SKIP（环境受限记档，非失败）。
"""
import json
import os
import sys
import time
import traceback

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from phase1_env import ensure_mysql_service

ensure_mysql_service()

HOST = os.environ.get('LABEL_STUDIO_HOST', 'http://127.0.0.1:8090')
TOKEN = os.environ.get('LABEL_STUDIO_TOKEN', '')
HEADERS = {'Authorization': 'Token %s' % TOKEN}

LABEL_CONFIG = '''<View>
  <Text name="text" value="$text"/>
  <Choices name="sentiment" toName="text" required="true">
    <Choice value="正面"/>
    <Choice value="负面"/>
  </Choices>
</View>'''

results = []


class SkipCheck(Exception):
    """环境受限的显式跳过（非失败）"""


def check(name, fn):
    try:
        fn()
        results.append((name, 'PASS', ''))
    except SkipCheck as e:
        results.append((name, 'SKIP', str(e)))
    except AssertionError as e:
        results.append((name, 'FAIL', str(e)))
    except Exception:
        results.append((name, 'ERROR', traceback.format_exc()))


def api(method, path, **kw):
    resp = requests.request(method, HOST + path, headers=HEADERS, timeout=30, **kw)
    assert resp.status_code // 100 == 2, '%s %s → HTTP %s %s' % (method, path, resp.status_code, resp.text[:200])
    return resp


def _load_launcher():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        'ls_launcher', os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                    'job-template', 'job', 'label-studio-import', 'launcher.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def scenario_import_export_roundtrip():
    """建项目 → import CSV → 写标注 → export JSON → 校验含标注 → 删项目（finally）"""
    launcher = _load_launcher()
    project_id = None
    tmp_csv = '/tmp/cube_d9_check_%d.csv' % time.time()
    out_path = '/tmp/cube_d9_check_%d.export.json' % time.time()
    with open(tmp_csv, 'w', encoding='utf-8') as f:
        f.write('text,sentiment\n这个产品很好用\n服务太差了\n')
    try:
        resp = api('POST', '/api/projects/', json={'title': 'cube-d9-check-%d' % time.time(),
                                                   'label_config': LABEL_CONFIG})
        project_id = resp.json()['id']
        # import（launcher 直调）
        args = type('Args', (), dict(label_studio_host=HOST, token=TOKEN, project_id=project_id,
                                     dataset_path=tmp_csv, format='auto'))()
        task_ids = launcher.run_import(args)
        assert len(task_ids) == 2, task_ids
        # 每任务写 1 条标注（annotated-only 导出的前提）
        for tid, label in zip(task_ids, ['正面', '负面']):
            api('POST', '/api/tasks/%d/annotations' % tid, json={
                'result': [{'from_name': 'sentiment', 'to_name': 'text', 'type': 'choices',
                            'value': {'choices': [label]}}], 'was_cancelled': False})
        # export（launcher 直调）
        args = type('Args', (), dict(label_studio_host=HOST, token=TOKEN, project_id=project_id,
                                     export_format='JSON', only_annotated='true', save_path=out_path))()
        launcher.run_export(args)
        with open(out_path, encoding='utf-8') as f:
            exported = json.load(f)
        assert len(exported) == 2, len(exported)
        labels = {a['result'][0]['value']['choices'][0] for t in exported for a in t.get('annotations', [])}
        assert labels == {'正面', '负面'}, labels
        print('  往返成功: project=%s, 2 任务导入+标注, 导出 %d 字节' % (project_id, os.path.getsize(out_path)))
    finally:
        if project_id:
            requests.delete('%s/api/projects/%s' % (HOST, project_id), headers=HEADERS, timeout=30)
        for path in (tmp_csv, out_path):
            if os.path.exists(path):
                os.remove(path)


def scenario_proxy_predict_direct():
    """直连 myapp 代理 predict 端点（真实 LLM）：校验响应形态（不校验具体标签值）"""
    from myapp import app
    # 运行时 LLM 配置经环境变量注入（config.py 无键，代理内 fallback）
    body = {'tasks': [{'data': {'text': '这款产品体验非常好'}}], 'label_config': LABEL_CONFIG}
    with app.test_client() as client:
        resp = client.post('/proxy/labelstudio/text/llm-proxy/predict', json=body)
    assert resp.status_code == 200, '%s %s' % (resp.status_code, resp.get_data(as_text=True)[:200])
    data = resp.get_json()
    # LS ML backend 契约：dict 带 results（裸数组被 LS 拒收——终审 C1 修复的回归断言）
    assert isinstance(data, dict) and 'results' in data, data
    assert len(data['results']) == 1, data
    entry = data['results'][0]
    assert entry['model_version'] == 'llm-proxy' and isinstance(entry['result'], list), entry
    if entry['result']:
        item = entry['result'][0]
        assert item['type'] == 'choices', item
        # 映射不变量：LLM 输出必被约束到候选域（与具体输出无关，可强断言）
        assert item['value']['choices'][0] in ('正面', '负面'), item
        print('  LLM 预测: %s' % item['value']['choices'])
    else:
        print('  LLM 输出未命中候选（形态合法，result 空数组）')


def scenario_proxy_end_to_end():
    """端到端：LS 注册 myapp 为 ML backend → predict/test 触发（分级探测 local IP 限制）"""
    from myapp import app
    candidate_urls = ['http://127.0.0.1:8080/proxy/labelstudio/text/llm-proxy']
    # 宿主局域网 IP（flask 监听 0.0.0.0）：绕过 ML_BLOCK_LOCAL_IP 的候选
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('8.8.8.8', 80))
        lan_ip = s.getsockname()[0]
        s.close()
        candidate_urls.append('http://%s:8080/proxy/labelstudio/text/llm-proxy' % lan_ip)
    except OSError:
        pass
    project_id = None
    ml_pk = None
    tmp_csv = '/tmp/cube_d9_ml_%d.csv' % time.time()
    with open(tmp_csv, 'w', encoding='utf-8') as f:
        f.write('text\n这个产品真不错\n')
    try:
        resp = api('POST', '/api/projects/', json={'title': 'cube-d9-ml-%d' % time.time(),
                                                   'label_config': LABEL_CONFIG})
        project_id = resp.json()['id']
        api('POST', '/api/projects/%s/import' % project_id,
            json=[{'data': {'text': '这个产品真不错'}}])
        last_err = None
        for url in candidate_urls:
            r = requests.post('%s/api/ml/' % HOST, headers=HEADERS, timeout=15,
                              json={'url': url, 'project': project_id})
            if r.status_code // 100 == 2:
                ml_pk = r.json()['id']
                break
            last_err = 'HTTP %s %s' % (r.status_code, r.text[:200])
        if not ml_pk:
            raise SkipCheck('ML backend 注册被拒（ML_BLOCK_LOCAL_IP 或网络隔离），最后错误: %s' % last_err)
        with app.test_client() as client:
            health = client.get('/proxy/labelstudio/text/llm-proxy/health')
            assert health.status_code == 200, health.status_code
        r = requests.post('%s/api/ml/%d/predict/test?random=true' % (HOST, ml_pk),
                          headers=HEADERS, timeout=100)
        assert r.status_code // 100 == 2, 'predict/test → HTTP %s %s' % (r.status_code, r.text[:300])
        print('  端到端成功: ml_backend=%s, predict/test 通过' % ml_pk)
    finally:
        if ml_pk:
            requests.delete('%s/api/ml/%d' % (HOST, ml_pk), headers=HEADERS, timeout=15)
        if project_id:
            requests.delete('%s/api/projects/%s' % (HOST, project_id), headers=HEADERS, timeout=30)
        if os.path.exists(tmp_csv):
            os.remove(tmp_csv)


def main():
    assert TOKEN, '缺少 LABEL_STUDIO_TOKEN（source .env.local）'
    check('往返: 建项目→import CSV→写标注→export JSON→清理', scenario_import_export_roundtrip)
    check('预标注直连: 代理 predict 端点（真实 LLM）', scenario_proxy_predict_direct)
    check('端到端: LS 注册 ML backend（127.0.0.1+局域网 IP 分级）', scenario_proxy_end_to_end)

    print()
    passed = failed = 0
    for name, status, detail in results:
        print('%s  %s' % (status, name))
        if status == 'PASS':
            passed += 1
        elif status in ('FAIL', 'ERROR'):
            failed += 1
            print(detail)
    print()
    print('结果: %d 通过 / %d 失败 / %d 跳过' % (passed, failed, len(results) - passed - failed))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
