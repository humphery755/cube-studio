# -*- coding: utf-8 -*-
"""yolo26 推理服务 Gradio 页面（上传图片推理 + API 说明）。

由 server.py 挂载到 /gradio；gradio 依赖惰性导入，便于纯函数单测。
"""
import os


def load_api_markdown(path, model_name, model_version):
    """读取 API 说明并替换模型名/版本占位符；文件不存在返回空串。"""
    if not path or not os.path.exists(path):
        return ''
    with open(path, encoding='utf-8') as f:
        text = f.read()
    return text.replace('MODEL_NAME', model_name).replace('MODEL_VERSION', model_version)


def build_demo(inference, model_name, model_version, api_md_path=None, examples=None):
    """构造 Gradio Blocks 页面。inference(image_path) 返回标注后的图片路径。"""
    import gradio as gr

    label = 'YOLO26 目标识别推理服务'
    describe = ('YOLO26 目标检测推理服务：上传图片返回检测框标注结果；'
                '接口详见「接口」页签。')
    demo_examples = examples or []
    api_markdown = load_api_markdown(api_md_path, model_name, model_version)

    with gr.Blocks(title=label, theme=gr.themes.Default(text_size='lg')) as demo:
        with gr.Row():
            gr.HTML(value='<h1 style="text-align: center; margin-bottom: 1rem">%s</h1>' % label)
        with gr.Row():
            gr.Markdown(value=describe)
        with gr.Row():
            with gr.Tab('推理'):
                with gr.Row():
                    with gr.Column(scale=1):
                        inputs = gr.Image(value=None, label='待推理图片', type='filepath')
                        submit_button = gr.Button('提交')
                    with gr.Column(scale=1):
                        outputs = gr.Image(label='图片输出结果')
                submit_button.click(inference, inputs=inputs, outputs=outputs)
                if demo_examples:
                    gr.Examples(examples=demo_examples, inputs=inputs, outputs=outputs,
                                fn=inference, cache_examples=False)
            with gr.Tab('接口'):
                gr.Markdown(value=api_markdown or '暂无接口说明')
    return demo
