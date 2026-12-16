"""chat 多模态媒体调用：OpenAI 兼容协议的 ASR/TTS/图片理解/文生图。

配置来自对话场景 service_config 的子对象：
  {"asr": {"url": ..., "headers": {...}, "model": ...}, "tts": {...},
   "image_to_text": {...}, "aigc": {...}}
未配置 url 抛 ChatMediaNotConfigured（明确提示，不允许静默跳过）；
服务请求失败抛 RuntimeError（系统错误快速失败）。
"""
import base64

import requests

DEFAULT_TIMEOUT = 60


class ChatMediaNotConfigured(Exception):
    """service_config 中缺少对应的多模态服务配置"""


def _require_url(cfg, name):
    url = (cfg or {}).get('url')
    if not url or not str(url).strip():
        raise ChatMediaNotConfigured(
            '未配置 %s 服务，请在对话场景的 service_config.%s 中填写 url' % (name, name))
    return str(url).rstrip('/')


def _headers(cfg):
    return (cfg or {}).get('headers') or {}


def _check_response(response, name):
    if response.status_code not in (200, 201):
        raise RuntimeError('%s 服务请求失败: %s %s' % (
            name, response.status_code, response.text[:200]))
    return response


def fetch_media_bytes(value, timeout=DEFAULT_TIMEOUT):
    """把 data URL（base64）或 http(s) URL 解析成字节；其它格式抛 ValueError"""
    value = str(value or '').strip()
    if value.startswith('data:'):
        header, _, payload = value.partition(',')
        if 'base64' not in header or not payload:
            raise ValueError('data URL 必须是 base64 编码: %s' % value[:50])
        return base64.b64decode(payload)
    if value.startswith('http://') or value.startswith('https://'):
        response = requests.get(value, timeout=timeout)
        response.raise_for_status()
        return response.content
    raise ValueError('不支持的媒体地址格式: %s' % value[:50])


def transcribe_audio(cfg, audio, filename='audio.wav'):
    """语音转文字：POST {url}/v1/audio/transcriptions（multipart file + model）"""
    url = _require_url(cfg, 'asr')
    audio_bytes = fetch_media_bytes(audio)
    response = requests.post(
        url + '/v1/audio/transcriptions',
        headers=_headers(cfg),
        files={'file': (filename, audio_bytes, 'audio/wav')},
        data={'model': cfg.get('model') or 'whisper-1'},
        timeout=DEFAULT_TIMEOUT,
    )
    return _check_response(response, 'asr').json()['text']


def synthesize_speech(cfg, text):
    """文字转语音：POST {url}/v1/audio/speech，返回音频字节"""
    url = _require_url(cfg, 'tts')
    response = requests.post(
        url + '/v1/audio/speech',
        headers=_headers(cfg),
        json={
            'model': cfg.get('model') or 'tts-1',
            'input': text,
            'voice': cfg.get('voice') or 'alloy',
        },
        timeout=DEFAULT_TIMEOUT,
    )
    return _check_response(response, 'tts').content


def describe_image(cfg, image, prompt):
    """图片理解：POST {url}/v1/chat/completions（OpenAI vision 消息格式）"""
    url = _require_url(cfg, 'image_to_text')
    response = requests.post(
        url + '/v1/chat/completions',
        headers=_headers(cfg),
        json={
            'model': cfg.get('model') or 'gpt-4o-mini',
            'messages': [{
                'role': 'user',
                'content': [
                    {'type': 'text', 'text': prompt},
                    {'type': 'image_url', 'image_url': {'url': image}},
                ],
            }],
        },
        timeout=DEFAULT_TIMEOUT,
    )
    return _check_response(response, 'image_to_text').json()['choices'][0]['message']['content']


def generate_image(cfg, prompt):
    """文生图：POST {url}/v1/images/generations，返回图片 url 或 data URL"""
    url = _require_url(cfg, 'aigc')
    response = requests.post(
        url + '/v1/images/generations',
        headers=_headers(cfg),
        json={
            'model': cfg.get('model') or 'dall-e-3',
            'prompt': prompt,
            'n': int(cfg.get('n') or 1),
            'size': cfg.get('size') or '1024x1024',
        },
        timeout=DEFAULT_TIMEOUT,
    )
    data = _check_response(response, 'aigc').json()['data'][0]
    if data.get('url'):
        return data['url']
    if data.get('b64_json'):
        return 'data:image/png;base64,' + data['b64_json']
    raise RuntimeError('aigc 服务未返回图片（无 url 与 b64_json）')
