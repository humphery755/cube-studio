# -*- coding: utf-8 -*-
"""structbert 文本分类 Gradio 推理服务（ModelScope pipeline 薄封装）。

启动：python server.py --model_dir <训练输出的 output 目录或 ModelScope model id>
依赖 modelscope/gradio 惰性导入，便于纯函数单测。
"""
import argparse
import os
import sys


def build_parser():
    parser = argparse.ArgumentParser('structbert 文本分类推理服务')
    parser.add_argument('--model_dir', type=str,
                        default='/mnt/{{creator}}/pipeline/example/structbert/output/output',
                        help='已训练模型目录（含 configuration.json）或 ModelScope model id')
    parser.add_argument('--host', type=str, default='0.0.0.0')
    parser.add_argument('--port', type=int, default=7860)
    return parser


def normalize_pipeline_output(output):
    """把 ModelScope text-classification pipeline 结果规整为 [(label, score)]。"""
    if output is None:
        raise ValueError('pipeline 返回为空')
    labels = output.get('labels') if isinstance(output, dict) else None
    scores = output.get('scores') if isinstance(output, dict) else None
    if labels is None or scores is None:
        raise ValueError('pipeline 返回缺少 labels/scores: %r' % (output,))
    return [(str(label), float(score)) for label, score in zip(labels, scores)]


def format_result_text(output):
    """预测结果格式化为 Gradio 文本框文本。"""
    pairs = normalize_pipeline_output(output)
    return '\n'.join('%s\t%.4f' % (label, score) for label, score in pairs)


def main(argv=None):
    args = build_parser().parse_args(argv)
    if not args.model_dir:
        raise ValueError('--model_dir 不能为空')
    import gradio as gr
    from modelscope.pipelines import pipeline
    from modelscope.utils.constant import Tasks

    if not os.path.exists(args.model_dir) and '/' not in args.model_dir:
        raise FileNotFoundError('模型目录不存在: %s' % args.model_dir)
    classifier = pipeline(Tasks.text_classification, model=args.model_dir)

    def predict(text):
        if text is None or not str(text).strip():
            raise ValueError('输入文本不能为空')
        return format_result_text(classifier(str(text)))

    demo = gr.Interface(fn=predict, inputs=gr.Textbox(lines=4, label='输入文本'),
                        outputs=gr.Textbox(lines=4, label='分类结果（label\\tscore）'),
                        title='StructBERT 文本分类推理服务')
    demo.launch(server_name=args.host, server_port=args.port)


if __name__ == '__main__':
    sys.exit(main())
