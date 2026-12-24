import http.server
import json
import os
import sys
import threading
import unittest

# 轻量加载 chat_media（不 import myapp 包）；用 importlib 直载而不是插 sys.path——
# 插 myapp/utils 会遮蔽真实 celery 包，让 discover 全域收集时其他测试 import myapp 循环导入
import importlib.util

_utils_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'myapp', 'utils')
_chat_media_spec = importlib.util.spec_from_file_location('chat_media', os.path.join(_utils_dir, 'chat_media.py'))
chat_media = importlib.util.module_from_spec(_chat_media_spec)
_chat_media_spec.loader.exec_module(chat_media)


class MockOpenAIServer(http.server.BaseHTTPRequestHandler):
    """本地 mock 的 OpenAI 兼容端点，记录收到的请求供断言"""

    def log_message(self, *args):
        pass

    def _json(self, payload, status=200):
        body = json.dumps(payload).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        # 供 fetch_media_bytes 的 http 下载分支测试
        body = b'HTTP_BYTES'
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        server = self.server
        server.requests.append({'path': self.path, 'headers': dict(self.headers)})
        if self.path == '/v1/audio/transcriptions':
            length = int(self.headers.get('Content-Length', 0))
            raw = self.rfile.read(length)
            boundary = self.headers['Content-Type'].split('boundary=')[1].encode()
            parts = raw.split(boundary)
            server.requests[-1]['multipart_names'] = [
                p.decode('utf-8', 'ignore') for p in parts if b'name="' in p
            ]
            self._json({'text': '你好世界'})
        elif self.path == '/v1/audio/speech':
            length = int(self.headers.get('Content-Length', 0))
            server.requests[-1]['json'] = json.loads(self.rfile.read(length))
            body = b'FAKE_MP3_BYTES'
            self.send_response(200)
            self.send_header('Content-Type', 'audio/mpeg')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == '/v1/chat/completions':
            length = int(self.headers.get('Content-Length', 0))
            server.requests[-1]['json'] = json.loads(self.rfile.read(length))
            self._json({'choices': [{'message': {'content': '图里有一只猫'}}]})
        elif self.path == '/v1/images/generations':
            length = int(self.headers.get('Content-Length', 0))
            server.requests[-1]['json'] = json.loads(self.rfile.read(length))
            self._json({'data': [{'url': 'http://img/1.png'}]})
        else:
            self._json({'error': 'not found'}, status=404)


def start_server(handler=MockOpenAIServer):
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    server.requests = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, 'http://127.0.0.1:%d' % server.server_address[1]


class ChatMediaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server, cls.base_url = start_server()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def cfg(self):
        return {'url': self.base_url, 'model': 'test-model'}

    def test_transcribe_audio_posts_multipart_and_parses_text(self):
        audio = 'data:audio/wav;base64,' + 'QUJD'.ljust(8, '=')
        text = chat_media.transcribe_audio(self.cfg(), audio)
        self.assertEqual(text, '你好世界')
        request = self.server.requests[-1]
        self.assertTrue(request['path'].startswith('/v1/audio/transcriptions'))
        self.assertTrue(any('file' in name for name in request['multipart_names']))
        self.assertTrue(any('model' in name for name in request['multipart_names']))

    def test_synthesize_speech_posts_json_and_returns_bytes(self):
        audio = chat_media.synthesize_speech(self.cfg(), '早上好')
        self.assertEqual(audio, b'FAKE_MP3_BYTES')
        request = self.server.requests[-1]
        self.assertEqual(request['path'], '/v1/audio/speech')
        self.assertEqual(request['json']['input'], '早上好')
        self.assertEqual(request['json']['model'], 'test-model')
        self.assertEqual(request['json']['voice'], 'alloy')

    def test_describe_image_sends_vision_messages_and_parses_content(self):
        answer = chat_media.describe_image(self.cfg(), 'http://img/cat.png', '这是什么')
        self.assertEqual(answer, '图里有一只猫')
        request = self.server.requests[-1]
        content = request['json']['messages'][0]['content']
        self.assertEqual(content[0], {'type': 'text', 'text': '这是什么'})
        self.assertEqual(content[1]['image_url']['url'], 'http://img/cat.png')

    def test_generate_image_prefers_url_and_falls_back_to_b64(self):
        url = chat_media.generate_image(self.cfg(), '一只猫')
        self.assertEqual(url, 'http://img/1.png')
        request = self.server.requests[-1]
        self.assertEqual(request['json']['prompt'], '一只猫')
        self.assertEqual(request['json']['n'], 1)

    def test_all_four_raise_not_configured_without_url(self):
        with self.assertRaises(chat_media.ChatMediaNotConfigured) as ctx:
            chat_media.transcribe_audio({}, 'data:audio/wav;base64,QUJD')
        self.assertIn('service_config.asr', str(ctx.exception))
        for fn, args in (
            (chat_media.synthesize_speech, ('x',)),
            (chat_media.describe_image, ('http://i/1.png', 'q')),
            (chat_media.generate_image, ('画猫',)),
        ):
            with self.assertRaises(chat_media.ChatMediaNotConfigured):
                fn({}, *args)

    def test_non_200_raises_runtime_error_with_status(self):
        with self.assertRaises(RuntimeError) as ctx:
            chat_media.generate_image({'url': self.base_url + '/nope'}, 'x')
        self.assertIn('404', str(ctx.exception))

    def test_fetch_media_bytes_data_url_and_http(self):
        import base64
        raw = base64.b64encode(b'hello').decode()
        self.assertEqual(chat_media.fetch_media_bytes('data:audio/wav;base64,' + raw), b'hello')
        self.assertEqual(chat_media.fetch_media_bytes(self.base_url + '/x.bin'), b'HTTP_BYTES')
        with self.assertRaises(ValueError):
            chat_media.fetch_media_bytes('ftp://bad')


if __name__ == '__main__':
    unittest.main()
