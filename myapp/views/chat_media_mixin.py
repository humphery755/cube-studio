"""chat 多模态视图方法：为 Chat_View_Base 提供 asr/tts/image_to_text/aigc 与 dall_e 实现。

历史缺陷：图文音分支调用不存在的 self.asr/self.tts/self.image_to_text/self.aigc，
openai+dall 分支调 self.chatgpt_dall_e（方法体只有 pass）——运行即 AttributeError。
本 mixin 用 myapp.utils.chat_media 的 OpenAI 兼容实现补齐；未配置返回明确错误文本（业务降级），
服务调用失败记录 ERROR 日志并返回失败状态（系统错误快速失败）。
"""
import base64
import logging

from myapp.utils.chat_media import (
    ChatMediaNotConfigured,
    describe_image,
    generate_image,
    synthesize_speech,
    transcribe_audio,
)


def build_messages(prompt_text, system_prompt=''):
    """组装对话消息：system_prompt 非空时前置 system 消息，为空时保持原单 user 消息行为"""
    messages = [{'role': 'user', 'content': prompt_text}]
    if system_prompt and str(system_prompt).strip():
        messages.insert(0, {'role': 'system', 'content': str(system_prompt)})
    return messages


class ChatMediaMixin:
    # 四个多模态方法的统一错误通道：(status, message)；status=1 时前端拿到明确文本而非 500
    def _media_call(self, name, chat, fn, *args):
        try:
            config = self._media_config(chat, name)
            return 0, fn(config, *args)
        except ChatMediaNotConfigured as e:
            return 1, str(e)
        except Exception as e:
            logging.error('%s 服务调用异常: %s', name, e, exc_info=True)
            return 1, '%s 调用失败: %s' % (name, e)

    def _media_config(self, chat, name):
        import json
        service_config = json.loads(chat.service_config) if chat.service_config else {}
        return service_config.get(name) or {}

    def asr(self, chat, search_audio):
        status, result = self._media_call('asr', chat, transcribe_audio, search_audio)
        return status, result

    def tts(self, chat, search_text):
        """返回 (status, 音频 data URL)；音频进 JSON 响应必须序列化为字符串"""
        status, audio_bytes = self._media_call('tts', chat, synthesize_speech, search_text)
        if status:
            return status, audio_bytes
        return 0, 'data:audio/mpeg;base64,' + base64.b64encode(audio_bytes).decode()

    def image_to_text(self, chat, search_image):
        prompt = '描述这张图片的内容'
        status, result = self._media_call('image_to_text', chat, describe_image, search_image, prompt)
        return status, result

    def aigc(self, chat, search_text):
        status, image = self._media_call('aigc', chat, generate_image, search_text)
        return status, image

    def chatgpt_dall_e(self, chat, search_text, stream=True):
        """openai 分支 dall 系模型的文生图入口（历史为空实现，返回 None 导致 500）"""
        status, image = self._media_call('aigc', chat, generate_image, search_text)
        if status:
            return {
                'status': 1,
                'finish': True,
                'message': image,
                'result': [{'text': str(image)}],
            }
        return {
            'status': 0,
            'finish': True,
            'message': 'success',
            'result': [{
                'text': '按照您的要求"%s"，绘制的图片' % search_text,
                'image': image,
            }],
        }
