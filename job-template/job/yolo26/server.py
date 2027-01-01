# -*- coding: utf-8 -*-
"""yolo26 推理服务：FastAPI（8080）+ Gradio + Label Studio ML Backend + RTSP 多路实时流。

上游能力：Ultralytics YOLO（AGPL-3.0）推理；FastAPI/Gradio 提供 HTTP 接口与上传推理页面。
接口契约对齐官方 05-任务模板/07-多媒体CV语音.md yolo26 节：
- POST /v1/models/{MODEL_NAME}/versions/{MODEL_VERSION}/predict  body {"image": base64}
- POST /demo/predict
- POST /labelstudio/{predict,setup}、GET /labelstudio/health
- GET / 重定向 /gradio（启用 --rtsp 时为多路网格页）
- 启用 RTSP 后额外 /rtsp/stream/{idx}（MJPEG）、/rtsp/health
"""
import argparse
import base64
import io
import json
import os
import threading
import time
import xml.etree.ElementTree as ET

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse

from labelstudio import LabelStudio_ML_Backend
from rtsp import StreamManager, parse_rtsp_urls, resolve_rtsp_setting

MODEL_NAME = os.getenv('KUBEFLOW_MODEL_NAME', 'yolo26')
MODEL_VERSION = os.getenv('KUBEFLOW_MODEL_VERSION', 'v20270101').replace('.', '')
DEFAULT_MODEL_PATH = os.getenv('MODELPATH', os.getenv('KUBEFLOW_MODEL_PATH', '/yolo26/yolo26n.pt'))


def _tolist(value):
    if value is None:
        return []
    if hasattr(value, 'tolist'):
        return value.tolist()
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def detect_device(env=None):
    source = os.environ if env is None else env
    raw = source.get('KFJ_TASK_RESOURCE_GPU', '') or source.get('RESOURCE_GPU', '')
    raw = str(raw).split('(')[0].split(',')[-1].strip()
    if not raw:
        return 'cpu'
    try:
        gpu = float(raw)
    except ValueError:
        raise ValueError('GPU 资源字段非法: %r' % raw)
    return 'cuda:0' if gpu > 0 else 'cpu'


def format_boxes(result):
    """Ultralytics Results → API 契约结构 {labels,scores,xywhs,orig_shape:[w,h]}（xywhs 为归一化中心框）。"""
    if result is None:
        return {'labels': [], 'scores': [], 'xywhs': [], 'orig_shape': [0, 0]}
    names = result.names
    boxes = result.boxes
    shape = getattr(result, 'orig_shape', (0, 0))
    height, width = int(shape[0]), int(shape[1])
    cls_list = _tolist(boxes.cls)
    conf_list = _tolist(boxes.conf)
    xywhn_list = _tolist(boxes.xywhn) if getattr(boxes, 'xywhn', None) is not None else []
    labels = []
    for cls_id in cls_list:
        idx = int(cls_id)
        if isinstance(names, dict):
            labels.append(names.get(idx, str(idx)))
        else:
            labels.append(names[idx] if 0 <= idx < len(names) else str(idx))
    scores = [float(v) for v in conf_list]
    xywhs = [[round(float(v), 6) for v in row] for row in xywhn_list]
    return {'labels': labels, 'scores': scores, 'xywhs': xywhs, 'orig_shape': [width, height]}


def format_demo_results(result):
    """demo 接口返回 {results: [{label, confidence, box(xyxy px)}]}。"""
    if result is None or getattr(result, 'boxes', None) is None:
        return {'results': []}
    names = result.names
    boxes = result.boxes
    cls_list = _tolist(boxes.cls)
    conf_list = _tolist(boxes.conf)
    xyxy_list = _tolist(boxes.xyxy)
    items = []
    for cls_id, conf, box in zip(cls_list, conf_list, xyxy_list):
        idx = int(cls_id)
        label = names.get(idx, str(idx)) if isinstance(names, dict) else str(idx)
        items.append({'label': label, 'confidence': float(conf),
                      'box': [float(v) for v in box]})
    return {'results': items}


def parse_label_config_labels(label_config):
    """从 Label Studio label_config XML 提取去重后的 Label value 列表（保留原大小写）。"""
    if not label_config:
        return []
    root = ET.fromstring(label_config)
    choices = []
    for item in root.findall('.//Label'):
        value = item.get('value')
        if value and value not in choices:
            choices.append(value)
    return choices


def boxes_to_labelstudio(pred, label_config):
    """把 format_boxes 结果转为 Label Studio rectanglelabels 预测结果。支持逗号分隔多值标签。"""
    choices = parse_label_config_labels(label_config)
    choice_lookup = {c.lower(): c for c in choices}
    width, height = int(pred['orig_shape'][0]), int(pred['orig_shape'][1])
    results = []
    for label, score, xywhn in zip(pred['labels'], pred['scores'], pred['xywhs']):
        candidates = [part.strip() for part in str(label).split(',')]
        matched = None
        for cand in candidates:
            if cand.lower() in choice_lookup:
                matched = choice_lookup[cand.lower()]
                break
        if matched is None:
            continue
        cx, cy, bw, bh = xywhn
        value = {
            'x': int((cx - bw / 2.0) * 100),
            'y': int((cy - bh / 2.0) * 100),
            'width': int(bw * 100),
            'height': int(bh * 100),
            'rotation': 0,
            'rectanglelabels': [matched],
        }
        results.append({
            'original_width': width,
            'original_height': height,
            'image_rotation': 0,
            'value': value,
            'from_name': 'label',
            'to_name': 'image',
            'type': 'rectanglelabels',
            'origin': 'prediction',
            'score': int(score * 100),
        })
    return results


def decode_image_base64(image_data, save_dir='input'):
    """base64 解码图片并落盘，返回本地路径；格式非法显式报错。"""
    if not image_data:
        raise ValueError('请求体缺少 image 字段')
    from PIL import Image
    raw = base64.b64decode(image_data)
    image = Image.open(io.BytesIO(raw))
    os.makedirs(save_dir, exist_ok=True)
    path = os.path.join(save_dir, '%d.jpg' % time.time_ns())
    image.convert('RGB').save(path, 'JPEG')
    return path


class ModelHolder:
    """线程安全加载 YOLO 模型（惰性 import ultralytics，避免测试导入本模块即加载重型依赖）。"""

    def __init__(self, model_path, device=None):
        self.model_path = model_path
        self.device = device or detect_device()
        self._model = None
        self._lock = threading.Lock()

    def get(self):
        with self._lock:
            if self._model is None:
                from ultralytics import YOLO
                self._model = YOLO(self.model_path)
            return self._model

    def predict(self, image_source, imgsz=640, conf=0.25):
        outputs = self.get().predict(source=image_source, imgsz=imgsz, conf=conf,
                                     device=self.device, verbose=False)
        return outputs[0] if outputs else None


def draw_result_image(result, save_dir='results'):
    """result.plot() BGR → 保存标注 jpg，返回路径（Gradio 输出）。"""
    from PIL import Image
    os.makedirs(save_dir, exist_ok=True)
    path = os.path.join(save_dir, '%d.jpg' % time.time_ns())
    if result is None:
        raise ValueError('模型未返回推理结果，无法绘制标注图')
    plotted = result.plot()
    Image.fromarray(plotted[..., ::-1]).save(path, 'JPEG')
    return path


def create_app(holder, model_name=None, model_version=None, rtsp_manager=None):
    """构造 FastAPI 应用；holder 提供 predict(image_path) → ultralytics result。"""
    model_name = model_name or MODEL_NAME
    model_version = model_version or MODEL_VERSION
    app = FastAPI()
    labelstudio = LabelStudio_ML_Backend()

    @app.post('/v1/models/{req_model}/versions/{req_version}/predict')
    async def predict(req_model: str, req_version: str, request: Request):
        data = await request.json()
        try:
            image_path = decode_image_base64(data.get('image'))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        result = holder.predict(image_path)
        return format_boxes(result)

    @app.post('/demo/predict')
    async def demo_predict(request: Request):
        data = await request.json()
        try:
            image_path = decode_image_base64(data.get('image'))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return format_demo_results(holder.predict(image_path))

    @app.post('/labelstudio/setup')
    async def labelstudio_setup(request: Request):
        data = await request.json()
        return labelstudio.setup(**data)

    @app.get('/labelstudio/health')
    async def labelstudio_health():
        return labelstudio.health()

    @app.post('/labelstudio/predict')
    async def labelstudio_predict(request: Request):
        data = await request.json()
        tasks = data.get('tasks', [])
        label_config = data.get('label_config', '')
        back = []
        for task in tasks:
            image_path = labelstudio.download_image(task['data']['image'])
            pred = format_boxes(holder.predict(image_path))
            result = boxes_to_labelstudio(pred, label_config)
            score = pred['scores'] or [0.0]
            back.append({
                'result': result,
                'score': int(sum(score) / max(len(score), 1) * 100),
                'model_version': '%s-%s' % (model_name, model_version),
            })
        return {'results': back, 'model_version': '%s-%s' % (model_name, model_version)}

    @app.get('/')
    async def index():
        if rtsp_manager is not None:
            cells = []
            for idx, item in enumerate(rtsp_manager.urls):
                cells.append(
                    '<div style="display:inline-block;margin:8px;text-align:center">'
                    '<img src="/rtsp/stream/%d" style="width:640px;height:480px;object-fit:contain">'
                    '<div>stream %d: %s</div></div>' % (idx, idx, item))
            return HTMLResponse('<html><body style="background:#111;color:#eee">%s</body></html>'
                                % ''.join(cells))
        return RedirectResponse(url='/gradio', status_code=302)

    if rtsp_manager is not None:
        @app.get('/rtsp/stream/{idx}')
        async def rtsp_stream(idx: int):
            if idx < 0 or idx >= len(rtsp_manager.urls):
                raise HTTPException(status_code=404, detail='stream index out of range')
            return StreamingResponse(rtsp_manager.mjpeg_generator(idx),
                                     media_type='multipart/x-mixed-replace; boundary=frame')

        @app.get('/rtsp/health')
        async def rtsp_health():
            return JSONResponse(rtsp_manager.snapshot_health())

    return app


def attach_gradio(app, holder, api_md_path, examples=None, model_name=None, model_version=None):
    """构建 Gradio 页面并挂载到 /gradio。"""
    import gradio as gr
    from app import build_demo
    model_name = model_name or MODEL_NAME
    model_version = model_version or MODEL_VERSION

    def inference(image_path):
        result = holder.predict(image_path)
        return draw_result_image(result)

    demo = build_demo(inference, model_name, model_version,
                      api_md_path=api_md_path, examples=examples)
    gr.mount_gradio_app(app, demo, path='/gradio')


def build_parser():
    parser = argparse.ArgumentParser('yolo26 推理服务')
    parser.add_argument('--rtsp', type=str, default='',
                        help='RTSP/RTMP 地址逗号分隔，或 demo（内置两路示例流）；不传时读取 RTSP_URLS')
    parser.add_argument('--model', type=str, default=DEFAULT_MODEL_PATH, help='YOLO 权重路径')
    parser.add_argument('--host', type=str, default='0.0.0.0')
    parser.add_argument('--port', type=int, default=8080)
    parser.add_argument('--imgsz', type=int, default=640)
    parser.add_argument('--conf_thres', type=float, default=0.25)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    rtsp_raw = args.rtsp or os.environ.get('RTSP_URLS', '')
    demo_mode = any(token.strip().lower() == 'demo'
                    for token in str(rtsp_raw).replace('，', ',').split(',') if token.strip())
    urls = resolve_rtsp_setting(args.rtsp, os.environ)
    if not os.path.exists(args.model):
        raise FileNotFoundError('模型文件不存在: %s' % args.model)
    holder = ModelHolder(args.model)
    manager = None
    if urls:
        manager = StreamManager(urls, args.model, imgsz=args.imgsz, conf_thres=args.conf_thres)
        manager.start(demo=demo_mode)
    try:
        api_md_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'yolo26_api.md')
        app = create_app(holder, rtsp_manager=manager)
        attach_gradio(app, holder, api_md_path)
        import uvicorn
        uvicorn.run(app, host=args.host, port=args.port)
    finally:
        if manager is not None:
            manager.stop()


if __name__ == '__main__':
    main()
