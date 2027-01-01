"""aihub-inference 算子：批量调用已部署的 AIHub 应用同步推理接口并写回结果文件。

输入支持 CSV（第一行为表头）与 JSONL；输出后缀 .jsonl 写 JSONL，其余写 CSV
（原列 + --output_column 列，值为推理 result 的 JSON 字符串）。
"""
import argparse
import csv
import json
import sys

import requests

DEFAULT_TIMEOUT = (10, 300)


def inference_url(aihub_name, version='', host=None, namespace='aihub', port=80):
    """默认应用地址：http://<name>.<namespace>:<port>/aihub/<name>/api/model/<name>/version/<version>/"""
    if host:
        base = host.rstrip('/') + '/aihub/%s/api/model/%s/version/%s/' % (aihub_name, aihub_name, version or 'latest')
        return base
    return 'http://%s.%s:%s/aihub/%s/api/model/%s/version/%s/' % (
        aihub_name, namespace, port, aihub_name, aihub_name, version or 'latest')


def read_records(input_file):
    if input_file.lower().endswith('.jsonl'):
        records = []
        with open(input_file, encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line:
                    records.append(json.loads(line))
        return records
    with open(input_file, encoding='utf-8', newline='') as f:
        return [dict(row) for row in csv.DictReader(f)]


def write_records(save_file, records):
    if save_file.lower().endswith('.jsonl'):
        with open(save_file, 'w', encoding='utf-8') as f:
            for record in records:
                f.write(json.dumps(record, ensure_ascii=False) + '\n')
        return save_file
    if not records:
        with open(save_file, 'w', encoding='utf-8', newline='') as f:
            f.write('')
        return save_file
    fieldnames = list(records[0].keys())
    with open(save_file, 'w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for record in records:
            writer.writerow(record)
    return save_file


def call_record(url, payload, timeout=DEFAULT_TIMEOUT):
    response = requests.post(url, json=payload, timeout=timeout, verify=False)
    if response.status_code != 200:
        raise RuntimeError('推理接口返回 HTTP %s: %s' % (response.status_code, response.text[:300]))
    try:
        body = response.json()
    except ValueError:
        raise RuntimeError('推理接口返回非 JSON 响应: %s' % response.text[:300])
    if body.get('status') not in (0, None):
        raise RuntimeError('推理失败: %s' % body.get('message'))
    return body.get('result', [])


def run(input_file, save_file, url, input_column='', output_column='result', timeout=DEFAULT_TIMEOUT):
    records = read_records(input_file)
    if not records:
        raise ValueError('输入文件没有数据: %s' % input_file)
    results = []
    for index, record in enumerate(records):
        if input_column:
            params = json.loads(record.get(input_column) or '{}')
        else:
            params = dict(record)
        try:
            result = call_record(url, params, timeout=timeout)
        except Exception as e:
            raise RuntimeError('第 %d 条记录推理失败: %s' % (index, e))
        out = dict(record)
        out[output_column] = json.dumps(result, ensure_ascii=False)
        results.append(out)
        print('已推理 %d/%d' % (index + 1, len(records)), flush=True)
    write_records(save_file, results)
    return results


def main(argv=None):
    parser = argparse.ArgumentParser('aihub-inference')
    parser.add_argument('--input_file', required=True)
    parser.add_argument('--save_file', required=True)
    parser.add_argument('--aihub_name', required=True)
    parser.add_argument('--aihub_version', default='')
    parser.add_argument('--host', default='')
    parser.add_argument('--namespace', default='aihub')
    parser.add_argument('--port', type=int, default=80)
    parser.add_argument('--input_column', default='')
    parser.add_argument('--output_column', default='result')
    args = parser.parse_args(argv)
    url = inference_url(args.aihub_name, version=args.aihub_version, host=args.host,
                        namespace=args.namespace, port=args.port)
    try:
        run(args.input_file, args.save_file, url, input_column=args.input_column,
            output_column=args.output_column)
        return 0
    except Exception as e:
        print('aihub-inference 失败: %s' % e, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
