# -*- coding: utf-8 -*-
"""chatgpt 批量调用入口（start.py）。

上游客户端：openai-python SDK（MIT，https://github.com/openai/openai-python），
通过 OpenAI 兼容的 /chat/completions 接口批量处理输入 prompt（文本/JSONL/JSON 数组）。
本脚本只做输入解析、并发调用与结果落盘，不实现模型推理。
"""
import argparse
import concurrent.futures
import json
import os
import sys

DEFAULT_API_BASE = 'https://api.openai.com/v1'


def build_parser():
    parser = argparse.ArgumentParser(description='chatgpt 批量调用（OpenAI 兼容接口）')
    parser.add_argument('--api_base', type=str, default=DEFAULT_API_BASE, help='OpenAI 兼容 API 地址')
    parser.add_argument('--api_key', type=str, default='', help='API Key（为空读环境变量 OPENAI_API_KEY）')
    parser.add_argument('--model', type=str, default='gpt-3.5-turbo', help='模型名')
    parser.add_argument('--input_file', type=str, default='', help='输入文件（txt/json/jsonl）')
    parser.add_argument('--input_field', type=str, default='prompt', help='json/jsonl 中的 prompt 字段名')
    parser.add_argument('--prompt', type=str, default='', help='单条 prompt（未传 input_file 时使用）')
    parser.add_argument('--output_file', type=str, default='chatgpt_output.jsonl', help='输出 jsonl 路径')
    parser.add_argument('--system_prompt', type=str, default='You are a helpful assistant.')
    parser.add_argument('--temperature', type=float, default=0.7)
    parser.add_argument('--top_p', type=float, default=0.95)
    parser.add_argument('--max_tokens', type=int, default=1024)
    parser.add_argument('--n', type=int, default=1, help='每条输入生成回复数')
    parser.add_argument('--concurrency', type=int, default=4, help='并发请求数')
    parser.add_argument('--max_retries', type=int, default=3, help='SDK 失败重试次数')
    parser.add_argument('--request_timeout', type=float, default=120.0, help='单请求超时（秒）')
    return parser


def load_prompts(input_file, prompt, input_field):
    """加载输入 prompts：单条 prompt / txt 按行 / jsonl / json 数组。"""
    if prompt:
        return [prompt]
    if not input_file:
        raise ValueError('--prompt 与 --input_file 至少配置一个')
    if not os.path.isfile(input_file):
        raise FileNotFoundError('输入文件不存在: %s' % input_file)
    with open(input_file, encoding='utf-8') as handle:
        content = handle.read().strip()
    if not content:
        raise ValueError('输入文件为空: %s' % input_file)
    prompts = []
    if input_file.endswith('.json'):
        data = json.loads(content)
        if not isinstance(data, list):
            raise ValueError('json 输入应为数组')
        for item in data:
            value = item.get(input_field) if isinstance(item, dict) else str(item)
            if not value:
                raise ValueError('json 项缺少字段 %s' % input_field)
            prompts.append(str(value))
    elif input_file.endswith('.jsonl'):
        for line in content.splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            value = row.get(input_field) if isinstance(row, dict) else None
            if not value:
                raise ValueError('jsonl 行缺少字段 %s: %s' % (input_field, line[:120]))
            prompts.append(str(value))
    else:
        prompts = [line for line in content.splitlines() if line.strip()]
    if not prompts:
        raise ValueError('输入文件未解析出有效 prompt: %s' % input_file)
    return prompts


def resolve_api_key(args):
    key = args.api_key or os.environ.get('OPENAI_API_KEY', '')
    if not key:
        raise ValueError('缺少 API Key：请传 --api_key 或设置环境变量 OPENAI_API_KEY')
    return key


def build_chat_messages(system_prompt, prompt):
    messages = []
    if system_prompt:
        messages.append({'role': 'system', 'content': system_prompt})
    messages.append({'role': 'user', 'content': prompt})
    return messages


def build_request_kwargs(args, prompt):
    return {
        'model': args.model,
        'messages': build_chat_messages(args.system_prompt, prompt),
        'temperature': args.temperature,
        'top_p': args.top_p,
        'max_tokens': args.max_tokens,
        'n': args.n,
    }


def _request_one(client, args, prompt):
    response = client.chat.completions.create(**build_request_kwargs(args, prompt))
    texts = [choice.message.content for choice in response.choices]
    usage = response.usage.model_dump() if getattr(response, 'usage', None) is not None else {}
    return {'prompt': prompt, 'responses': texts, 'model': args.model, 'usage': usage}


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.concurrency <= 0:
        raise ValueError('--concurrency 必须为正整数')
    api_key = resolve_api_key(args)
    prompts = load_prompts(args.input_file, args.prompt, args.input_field)
    from openai import OpenAI
    client = OpenAI(base_url=args.api_base, api_key=api_key,
                    max_retries=args.max_retries, timeout=args.request_timeout)
    results = [None] * len(prompts)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        future_map = {
            pool.submit(_request_one, client, args, prompt): index
            for index, prompt in enumerate(prompts)
        }
        for future in concurrent.futures.as_completed(future_map):
            index = future_map[future]
            results[index] = future.result()
    out_dir = os.path.dirname(os.path.abspath(args.output_file))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.output_file, 'w', encoding='utf-8') as handle:
        for index, row in enumerate(results):
            handle.write(json.dumps(dict(row, index=index), ensure_ascii=False) + '\n')
    print('chatgpt finished %d prompts -> %s' % (len(results), args.output_file), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
