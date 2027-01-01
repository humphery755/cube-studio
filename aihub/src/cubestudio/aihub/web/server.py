"""AIHub 应用 Web 运行时（FastAPI + Gradio + Celery）。

路由（对齐文档「AIHub 模型市场」）：
- POST /aihub/<name>/api/model/<name>/version/<ver>/   同步推理
- POST/GET/DELETE /aihub/<name>/api/async/             异步推理（需 REDIS_URL）
- GET  /aihub/<name>/api/health/ 与 GET /health        健康检查
- GET  /aihub/<name>/api/result/<path>                 推理产物（图片/音频/视频）访问
- GET/POST /labelstudio/{health,setup,predict}         Label Studio ML Backend 自动化标注
- /gradio/aihub/<name>/                                Gradio Web 界面
"""
import json
import logging
import os
import urllib.parse

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from cubestudio.aihub.web import celery_app

LOG = logging.getLogger(__name__)
MEDIA_KEYS = ('image', 'audio', 'video')


class InferenceError(ValueError):
    """推理输入/输出错误（业务错误，返回 HTTP 400）"""


def normalize_output(model, result, base_url='', app_dir=None):
    """规范化 inference 返回值：[{...}]；媒体相对路径转成可访问的结果 URL。"""
    app_dir = os.path.abspath(app_dir or os.getcwd())
    items = result if isinstance(result, list) else [result]
    normalized = []
    for item in items:
        if not isinstance(item, dict):
            normalized.append({'text': str(item)})
            continue
        out = dict(item)
        for key in MEDIA_KEYS:
            value = out.get(key)
            if value in (None, ''):
                continue
            value = str(value)
            if value.startswith(('http://', 'https://')):
                continue
            abs_path = os.path.abspath(value if os.path.isabs(value) else os.path.join(app_dir, value))
            rel_path = os.path.relpath(abs_path, app_dir)
            if rel_path.startswith('..'):
                raise InferenceError('推理结果文件不在应用目录内: %s' % value)
            result_path = '/aihub/%s/api/result/%s' % (model.name, urllib.parse.quote(rel_path))
            out[key] = urllib.parse.urljoin(base_url, result_path) if base_url else result_path
        normalized.append(out)
    if not normalized:
        raise InferenceError('推理结果为空')
    return normalized


def run_model_inference(model, params, base_url='', app_dir=None):
    """执行一次推理（同步接口与 Celery 异步任务共用）：懒加载模型并规范化输出。"""
    if not getattr(model, 'has_load', False):
        model.load_model()
        model.has_load = True
    result = model.inference(**params)
    return normalize_output(model, result, base_url=base_url, app_dir=app_dir)


def _error(status_code, message):
    return JSONResponse(status_code=status_code, content={'status': 1, 'message': message, 'result': []})


async def _json_body(request):
    try:
        body = await request.json()
    except Exception:
        return None
    return body if isinstance(body, dict) else None


def _validate_params(model, body):
    if not isinstance(body, dict):
        raise InferenceError('请求体必须是 JSON 对象')
    try:
        return model.validate_inputs(model.inference_inputs, body)
    except ValueError as e:
        raise InferenceError(str(e))


# ---- Gradio Web 界面 ----
def _gradio_input(gr, field):
    if field.type == 'image':
        return gr.Image(label=field.label, type='filepath')
    if field.type == 'audio':
        return gr.Audio(label=field.label, type='filepath')
    if field.type == 'video':
        return gr.Video(label=field.label)
    if field.type == 'file':
        return gr.File(label=field.label, type='filepath')
    if field.type == 'number':
        value = None if field.default in ('', None) else field.default
        return gr.Number(label=field.label, value=value)
    if field.type == 'select':
        return gr.Dropdown(label=field.label, choices=field.choices or [], value=field.default or None)
    return gr.Textbox(label=field.label, value=str(field.default or ''), lines=3)


def _gradio_output(gr, name):
    if name == 'image':
        return gr.Image(label=name)
    if name == 'audio':
        return gr.Audio(label=name)
    if name == 'video':
        return gr.Video(label=name)
    if name == 'markdown':
        return gr.Markdown(label=name)
    if name == 'html':
        return gr.HTML(label=name)
    return gr.Textbox(label=name)


def build_gradio_demo(model, app_dir=None):
    try:
        import gradio as gr
    except ImportError as e:
        raise RuntimeError('未安装 gradio，无法启动 AIHub Web 界面（pip install gradio）') from e
    output_names = list(model.inference_outputs or ['text'])
    input_components = [_gradio_input(gr, field) for field in model.inference_inputs]
    output_components = [_gradio_output(gr, name) for name in output_names]

    def fn(*values):
        if not getattr(model, 'has_load', False):
            model.load_model()
        params = {}
        for field, value in zip(model.inference_inputs, values):
            params[field.name] = field.validate(field.default if value is None else value)
        result = model.inference(**params)
        items = result if isinstance(result, list) else [result]
        outputs = []
        for name in output_names:
            found = [str(item.get(name)) for item in items
                     if isinstance(item, dict) and item.get(name) not in (None, '')]
            if name in ('text', 'markdown', 'html'):
                outputs.append('\n'.join(found))
            else:
                outputs.append(found[0] if found else None)
        return outputs if len(outputs) > 1 else outputs[0]

    examples = []
    for example in model.web_examples or []:
        example_input = example.get('input') if isinstance(example, dict) else None
        if isinstance(example_input, dict):
            examples.append([example_input.get(field.name, '') for field in model.inference_inputs])
    return gr.Interface(
        fn=fn, inputs=input_components, outputs=output_components,
        examples=examples or None, title=model.label or model.name,
        description=model.describe or '')


def attach_gradio(app, model, path=None, app_dir=None):
    import gradio as gr
    demo = build_gradio_demo(model, app_dir=app_dir)
    return gr.mount_gradio_app(app, demo, path=path or '/gradio/aihub/%s' % model.name)


# ---- FastAPI 应用 ----
def create_app(model, mount_gradio=False, app_dir=None):
    """创建 AIHub 运行时 FastAPI 应用。

    mount_gradio：是否挂载 /gradio/aihub/<name>/ 界面（serve 启动时为 True）。
    """
    app_dir = os.path.abspath(app_dir or os.getcwd())
    app = FastAPI(title=model.label or model.name)

    def wrong_model(app_name, model_name=None):
        if app_name != model.name or (model_name is not None and model_name != model.name):
            return _error(404, '模型不存在: %s' % (model_name or app_name))
        return None

    @app.get('/health')
    def health():
        return {'status': 0, 'model': model.name, 'version': model.version,
                'loaded': bool(getattr(model, 'has_load', False))}

    @app.get('/aihub/{app_name}/api/health/')
    def health_app(app_name: str):
        mismatch = wrong_model(app_name)
        if mismatch:
            return mismatch
        return health()

    @app.post('/aihub/{app_name}/api/model/{model_name}/version/{version}/')
    async def sync_inference(app_name: str, model_name: str, version: str, request: Request):
        mismatch = wrong_model(app_name, model_name)
        if mismatch:
            return mismatch
        try:
            body = await request.json()
        except Exception:
            return _error(400, '请求体不是合法 JSON')
        try:
            params = _validate_params(model, body)
        except InferenceError as e:
            return _error(400, str(e))
        try:
            result = await run_in_threadpool(
                run_model_inference, model, params, str(request.base_url), app_dir)
        except InferenceError as e:
            return _error(400, str(e))
        except Exception as e:
            LOG.exception('aihub 同步推理失败')
            return _error(500, '推理失败: %s' % e)
        return {'status': 0, 'result': result, 'message': 'success'}

    @app.post('/aihub/{app_name}/api/async/')
    async def async_submit(app_name: str, request: Request):
        mismatch = wrong_model(app_name)
        if mismatch:
            return mismatch
        if not celery_app.is_enabled():
            return _error(503, '未配置 REDIS_URL，异步推理接口未启用')
        body = await _json_body(request)
        if body is None:
            return _error(400, '请求体必须是 JSON 对象')
        callback_url = body.get('callback_url')
        raw_tasks = body.get('tasks') if 'tasks' in body else [body]
        if not isinstance(raw_tasks, list) or not raw_tasks:
            return _error(400, 'tasks 必须是非空数组')
        validated = []
        for raw_task in raw_tasks:
            try:
                validated.append(_validate_params(model, raw_task))
            except InferenceError as e:
                return _error(400, str(e))
        try:
            task_ids = [celery_app.submit_inference(params, callback_url=callback_url)
                        for params in validated]
        except Exception as e:
            LOG.exception('aihub 异步推理提交失败')
            return _error(500, '提交异步推理任务失败: %s' % e)
        return {'status': 0, 'task_ids': task_ids,
                'message': '已提交 %d 个异步推理任务' % len(task_ids)}

    @app.get('/aihub/{app_name}/api/async/')
    def async_query(app_name: str, task_ids: str = ''):
        mismatch = wrong_model(app_name)
        if mismatch:
            return mismatch
        if not celery_app.is_enabled():
            return _error(503, '未配置 REDIS_URL，异步推理接口未启用')
        ids = [item.strip() for item in (task_ids or '').split(',') if item.strip()]
        if not ids:
            return _error(400, '缺少 task_ids 查询参数')
        return {'status': 0, 'data': celery_app.query_tasks(ids)}

    @app.delete('/aihub/{app_name}/api/async/')
    async def async_cancel(app_name: str, request: Request):
        mismatch = wrong_model(app_name)
        if mismatch:
            return mismatch
        if not celery_app.is_enabled():
            return _error(503, '未配置 REDIS_URL，异步推理接口未启用')
        body = await _json_body(request)
        if body is None:
            return _error(400, '请求体必须是 JSON 对象')
        ids = body.get('task_ids')
        if not isinstance(ids, list) or not ids:
            return _error(400, 'task_ids 必须是非空数组')
        cancelled, rejected = celery_app.cancel_tasks(ids)
        message = '已取消 %d 个任务' % len(cancelled)
        if rejected:
            message += '，%d 个任务无法取消' % len(rejected)
        return {'status': 0, 'message': message,
                'result': {'cancelled': cancelled, 'not_cancelled': rejected}}

    @app.get('/aihub/{app_name}/api/result/{file_path:path}')
    def result_file(app_name: str, file_path: str):
        mismatch = wrong_model(app_name)
        if mismatch:
            return mismatch
        abs_path = os.path.realpath(os.path.join(app_dir, file_path))
        root = os.path.realpath(app_dir)
        if abs_path != root and not abs_path.startswith(root + os.sep):
            raise HTTPException(status_code=403, detail='禁止访问应用目录之外的文件')
        if not os.path.isfile(abs_path):
            raise HTTPException(status_code=404, detail='文件不存在')
        return FileResponse(abs_path)

    @app.get('/labelstudio/health')
    @app.post('/labelstudio/health')
    def labelstudio_health():
        return model.labelstudio_health()

    @app.post('/labelstudio/setup')
    async def labelstudio_setup(request: Request):
        body = await _json_body(request)
        if body is None:
            return _error(400, '请求体必须是 JSON 对象')
        return await run_in_threadpool(model.labelstudio_setup, **body)

    @app.post('/labelstudio/predict')
    async def labelstudio_predict(request: Request):
        body = await _json_body(request)
        if body is None:
            return _error(400, '请求体必须是 JSON 对象')
        try:
            return await run_in_threadpool(model.labelstudio_predict, **body)
        except NotImplementedError as e:
            return _error(501, str(e) or '应用未实现自动化标注 labelstudio_predict')
        except Exception as e:
            LOG.exception('aihub 自动化标注 predict 失败')
            return _error(500, '自动化标注失败: %s' % e)

    if mount_gradio:
        try:
            import gradio  # noqa: F401
        except ImportError as e:
            raise RuntimeError('未安装 gradio，无法启动 AIHub Web 界面（pip install gradio）') from e
        attach_gradio(app, model, path='/gradio/aihub/%s' % model.name, app_dir=app_dir)

    app.state.aihub_model = model
    return app


def serve(model, host='0.0.0.0', port=80):
    """启动应用服务：FastAPI + Gradio；配置了 REDIS_URL 时同时拉起 Celery worker。"""
    app = create_app(model, mount_gradio=True)
    worker = None
    if celery_app.is_enabled():
        celery_app.set_model(model)
        worker = celery_app.start_worker()
    try:
        import uvicorn
        uvicorn.run(app, host=host, port=int(port))
    finally:
        if worker is not None and worker.poll() is None:
            worker.terminate()
