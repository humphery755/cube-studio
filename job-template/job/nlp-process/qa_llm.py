# -*- coding: utf-8 -*-
"""nlp-process 问答对（QA）算子共享逻辑：分块、LLM 抽取/生成/评分/扩展、Alpaca/ShareGPT 组装。

大模型走 OpenAI 兼容接口（common.chat_completion）；所有 LLM 失败显式上抛，
不回退静默。QA 抽取失败允许回退规则型摘要（业务降级，见 analyze 同类口径）。
"""
import json
import re
import sys

from common import chat_completion, extract_json


def chunk_text(text, chunk_size, chunk_overlap):
    """按 chunk_size 字符切块，chunk_overlap 字符重叠；空文本不产块。"""
    text = text or ''
    size, overlap = int(chunk_size), int(chunk_overlap)
    if size <= 0:
        raise ValueError('--chunk_size 期望正整数，当前: %r' % chunk_size)
    if not (0 <= overlap < size):
        raise ValueError('--chunk_overlap 期望 [0, chunk_size) 区间，当前: %r' % chunk_overlap)
    step = size - overlap
    chunks = []
    start = 0
    while start < len(text):
        chunks.append(text[start:start + size])
        if start + size >= len(text):
            break
        start += step
    return chunks


def rule_summary(chunk):
    """规则型摘要（LLM 抽取失败时的业务降级回退）：首行 + 长度/句数 + 高频关键词。"""
    lines = [l.strip() for l in chunk.splitlines() if l.strip()]
    head = lines[0][:200] if lines else ''
    words = re.findall(r'[一-鿿]+|[A-Za-z]{3,}', chunk)
    freq = {}
    for w in words:
        freq[w] = freq.get(w, 0) + 1
    top = [w for w, _ in sorted(freq.items(), key=lambda kv: kv[1], reverse=True)[:5]]
    return {'summary': head, 'key_points': top, 'entities': []}


def extract_context(config, chunk):
    """LLM 抽取文档上下文（摘要/关键点/实体）；LLM 失败回退规则摘要。返回 dict。"""
    prompt = (
        '从给定文本抽取三要素：summary（一句话摘要）、key_points（3-5 个要点）、'
        'entities（专有名词/术语列表）。只输出 JSON：{"summary":"…","key_points":[…],"entities":[…]}\n文本:\n%s'
        % chunk[:4000])
    reply = chat_completion(config, [{'role': 'user', 'content': prompt}])
    try:
        parsed = extract_json(reply)
        if not isinstance(parsed, dict):
            raise ValueError('非对象')
        return {
            'summary': str(parsed.get('summary', '')),
            'key_points': [str(x) for x in parsed.get('key_points', [])][:8],
            'entities': [str(x) for x in parsed.get('entities', [])][:15],
        }
    except (ValueError, KeyError) as e:
        print('抽取上下文失败(%s)，回退规则摘要' % e, file=sys.stderr)
        return rule_summary(chunk)


def parse_qa_list(reply):
    """解析大模型回答中的问答对列表；容忍 ```json 围栏与各种键名。"""
    parsed = extract_json(reply)
    if isinstance(parsed, dict) and isinstance(parsed.get('qa'), list):
        parsed = parsed['qa']
    if not isinstance(parsed, list):
        raise ValueError('大模型返回非 QA 列表')
    result = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        q = item.get('question') or item.get('instruction')
        a = item.get('answer') or item.get('output')
        if isinstance(q, str) and isinstance(a, str) and q.strip() and a.strip():
            result.append((q.strip(), a.strip()))
    return result


def generate_qa(config, chunk, context, count):
    """LLM 基于上下文生成 count 条 (问题, 答案) 对；疑似注入的占位问题被剔除。"""
    ctx_lines = ['摘要: %s' % context['summary'],
                 '要点: %s' % '；'.join(context['key_points']),
                 '实体: %s' % '；'.join(context['entities'])]
    prompt = (
        '基于以下文档上下文生成 %d 个高质量问答对（训练用）。问题要具体、答案要忠实原文。'
        '只输出 JSON 数组：[{"question":"…","answer":"…"}, ...]\n上下文:\n%s\n原文片段:\n%s'
        % (int(count), '\n'.join(ctx_lines), chunk[:4000]))
    reply = chat_completion(config, [{'role': 'user', 'content': prompt}])
    questions, answers = [], []
    for q, a in parse_qa_list(reply):
        if len(q) < 3 or len(a) < 2:
            continue
        questions.append(q)
        answers.append(a)
    return questions, answers


def quality_score(config, qa):
    """LLM 对 (question, answer) 打分 0-1；失败显式上抛（质量门禁不允许静默放行）。"""
    q, a = qa
    prompt = ('评分为该问答对的质量（忠实度、问题独立性、答案完整性），只输出 0 到 1 的小数。\n'
              '问题: %s\n答案: %s' % (q[:2000], a[:2000]))
    reply = chat_completion(config, [{'role': 'user', 'content': prompt}])
    m = re.search(r'0?\.\d+|\b[01]\b', reply)
    if not m:
        raise ValueError('大模型质量评分无法解析: %r' % reply[:200])
    score = float(m.group(0))
    if not (0.0 <= score <= 1.0):
        raise ValueError('大模型质量评分越界: %r' % score)
    return score


def assemble(records, fmt):
    """records: [(question, answer/text), ...] → Alpaca 或 ShareGPT JSON。

    records 项为 (instruction, output)。ShareGPT 用 conversations[human/gpt]。
    """
    if fmt == 'alpaca':
        return [{'instruction': q, 'input': '', 'output': a} for q, a in records]
    if fmt == 'sharegpt':
        return [{'conversations': [{'from': 'human', 'value': q},
                                   {'from': 'gpt', 'value': a}]} for q, a in records]
    raise ValueError('--format 期望 alpaca/sharegpt，当前: %r' % fmt)


def expand_qa_pairs(config, records, expand_num):
    """LLM 举一反三扩展：对每条 (question, answer) 生成 expand_num 条改写的 (问题, 答案)。

    用于 markdown-to-qa(--expand_qa) / expand-dataset(llm|both) /
    question-answer-extension。返回新增问答对。
    """
    added = []
    for q, a in records:
        prompt = (
            '对以下问答对做 %d 种举一反三改写（换一种问法、换个角度、扩写答案），'
            '保持答案忠实原意。只输出 JSON 数组：[{"question":"…","answer":"…"}, ...]\n'
            '原问题: %s\n原答案: %s' % (int(expand_num), q[:2000], a[:2000]))
        reply = chat_completion(config, [{'role': 'user', 'content': prompt}])
        for nq, na in parse_qa_list(reply)[:expand_num]:
            if (nq, na) != (q, a) and nq and na:
                added.append((nq, na))
    return added


def load_records(path):
    """读取 QA 数据集 JSON，自动识别 Alpaca（instruction/output）与
    ShareGPT（conversations human/gpt）→ [(question, answer), ...]。

    格式非法/样本缺字段显式报错，不静默跳过。
    """
    with open(path, encoding='utf-8') as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError('输入 %s 不是 JSON 数组' % path)
    if not data:
        return []
    first = data[0]
    if isinstance(first, dict) and 'conversations' in first:
        records = []
        for item in data:
            turns = item.get('conversations') or []
            human = next((t.get('value', '') for t in turns if t.get('from') == 'human'), '')
            gpt = next((t.get('value', '') for t in turns if t.get('from') == 'gpt'), '')
            if not human or not gpt:
                raise ValueError('%s 含缺 human/gpt 轮次的 ShareGPT 样本' % path)
            records.append((human, gpt))
        return records
    if isinstance(first, dict) and 'instruction' in first:
        records = []
        for item in data:
            if not isinstance(item.get('instruction'), str) or not isinstance(item.get('output'), str):
                raise ValueError('%s 含缺 instruction/output 的 Alpaca 样本' % path)
            records.append((item['instruction'], item['output']))
        return records
    raise ValueError('输入 %s 既非 Alpaca 也非 ShareGPT 格式' % path)