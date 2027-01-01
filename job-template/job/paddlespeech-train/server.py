# -*- coding: utf-8 -*-
"""paddlespeech FastSpeech2 TTS Gradio 推理服务（PaddleSpeech TTSExecutor 薄封装）。

启动：python server.py --model_dir <训练输出目录> --voc <声码器模型> ...
依赖 paddlespeech/gradio 惰性导入，便于纯函数单测。
"""
import argparse
import os
import sys


def build_parser():
    parser = argparse.ArgumentParser('paddlespeech TTS 推理服务')
    parser.add_argument('--model_dir', type=str,
                        default='/mnt/{{creator}}/pipeline/example/paddlespeech/output',
                        help='训练输出目录（含 run_config.yaml 与 checkpoints/）')
    parser.add_argument('--config', type=str, default='',
                        help='FastSpeech2 配置 yaml；留空取 model_dir/run_config.yaml')
    parser.add_argument('--checkpoint', type=str, default='',
                        help='声学模型 checkpoint(.pdz)；留空自动取 model_dir/checkpoints 最新')
    parser.add_argument('--phones_dict', type=str, default='', help='phone_id_map.txt 路径')
    parser.add_argument('--speaker_dict', type=str, default='', help='speaker_id_map.txt 路径（可选）')
    parser.add_argument('--lang', type=str, default='zh', help='语种 zh/en')
    parser.add_argument('--spk_id', type=int, default=0, help='说话人 id')
    parser.add_argument('--voc', type=str, default='pwgan_aishell3', help='PaddleSpeech 声码器模型名')
    parser.add_argument('--voc_dir', type=str, default='', help='声码器预训练模型目录')
    parser.add_argument('--host', type=str, default='0.0.0.0')
    parser.add_argument('--port', type=int, default=7860)
    return parser


def resolve_checkpoint(model_dir, checkpoint=''):
    """定位 .pdz 声学模型 checkpoint；缺失显式报错。"""
    if checkpoint:
        if not os.path.isfile(checkpoint):
            raise FileNotFoundError('checkpoint 不存在: %s' % checkpoint)
        return os.path.abspath(checkpoint)
    ckpt_dir = os.path.join(model_dir, 'checkpoints')
    candidates = []
    if os.path.isdir(ckpt_dir):
        for name in os.listdir(ckpt_dir):
            if name.endswith('.pdz'):
                candidates.append(os.path.join(ckpt_dir, name))
    if not candidates:
        raise FileNotFoundError('未在 %s 下找到 .pdz checkpoint' % ckpt_dir)
    return max(sorted(candidates), key=lambda p: os.path.getmtime(p))


def resolve_config(model_dir, config=''):
    if config:
        if not os.path.isfile(config):
            raise FileNotFoundError('配置文件不存在: %s' % config)
        return os.path.abspath(config)
    path = os.path.join(model_dir, 'run_config.yaml')
    if not os.path.isfile(path):
        raise FileNotFoundError('未找到 %s（请先训练或显式传 --config）' % path)
    return path


def build_tts_kwargs(args, config_path, checkpoint):
    """构造 TTSExecutor 调用参数字典（纯函数，便于单测）。"""
    kwargs = {
        'text': '',
        'output': '',
        'lang': args.lang,
        'am_config': config_path,
        'am_ckpt': checkpoint,
        'voc': args.voc,
        'spk_id': int(args.spk_id),
    }
    if args.phones_dict:
        kwargs['phones_dict'] = args.phones_dict
    if args.speaker_dict:
        kwargs['speaker_dict'] = args.speaker_dict
    if args.voc_dir:
        kwargs['voc_config'] = os.path.join(args.voc_dir, 'default.yaml')
        kwargs['voc_ckpt'] = os.path.join(args.voc_dir, 'snapshot_iter_1000000.pdz')
        kwargs['voc_stat'] = os.path.join(args.voc_dir, 'feats_stats.npy')
    return kwargs


def main(argv=None):
    args = build_parser().parse_args(argv)
    config_path = resolve_config(args.model_dir, args.config)
    checkpoint = resolve_checkpoint(args.model_dir, args.checkpoint)
    import gradio as gr
    from paddlespeech.cli.tts import TTSExecutor
    executor = TTSExecutor()
    base_kwargs = build_tts_kwargs(args, config_path, checkpoint)

    def synthesize(text):
        if not text or not str(text).strip():
            raise ValueError('输入文本不能为空')
        output = os.path.join('/tmp', 'tts_%d.wav' % os.getpid())
        kwargs = dict(base_kwargs)
        kwargs['text'] = str(text)
        kwargs['output'] = output
        executor(**kwargs)
        return output

    demo = gr.Interface(fn=synthesize, inputs=gr.Textbox(lines=3, label='输入文本'),
                        outputs=gr.Audio(label='合成音频', type='filepath'),
                        title='PaddleSpeech FastSpeech2 TTS 推理服务')
    demo.launch(server_name=args.host, server_port=args.port)


if __name__ == '__main__':
    sys.exit(main())
