"""异步推理任务队列：Celery + Redis（成熟框架）。

- 仅在配置了有效 REDIS_URL（非本地默认值 redis://localhost:6379/0）时启用；
- 队列名取环境变量 APPNAME（按应用隔离）；
- 任务开始执行时主动设置自定义状态 PROCESSING；
- 推理完成/失败后若有 callback_url 则 POST 通知（成功带 result，失败带 error）。
"""
import importlib.util
import logging
import os
import subprocess
import sys

from celery import Celery

LOG = logging.getLogger(__name__)

DEFAULT_REDIS_URL = 'redis://localhost:6379/0'
_MODEL = None


def redis_url():
    return (os.getenv('REDIS_URL') or '').strip()


def is_enabled():
    """异步接口开关：REDIS_URL 已配置且非本地默认值。"""
    url = redis_url()
    return bool(url) and url != DEFAULT_REDIS_URL


def queue_name():
    return os.getenv('APPNAME') or 'aihub'


celery_app = Celery('aihub')
celery_app.conf.update(
    broker_url=redis_url() or DEFAULT_REDIS_URL,
    result_backend=redis_url() or DEFAULT_REDIS_URL,
    task_default_queue=queue_name(),
    task_ignore_result=False,
    broker_connection_retry_on_startup=True,
)


def set_model(model):
    global _MODEL
    _MODEL = model


def get_model():
    global _MODEL
    if _MODEL is None:
        _MODEL = _load_model_from_app_dir()
    return _MODEL


def _load_model_from_app_dir():
    """Celery worker 独立进程加载应用模型：cwd（或 AIHUB_APP_DIR）下 app.py 的 model 实例。"""
    app_dir = os.getenv('AIHUB_APP_DIR') or os.getcwd()
    app_file = os.path.join(app_dir, 'app.py')
    if not os.path.isfile(app_file):
        raise RuntimeError('找不到应用入口文件: %s' % app_file)
    spec = importlib.util.spec_from_file_location('aihub_worker_app', app_file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    model = getattr(module, 'model', None)
    if model is None:
        raise RuntimeError('%s 中未定义 model 实例' % app_file)
    if not getattr(model, 'has_load', False):
        model.load_model(save_model_dir=os.getenv('MODEL_PATH') or None)
        model.has_load = True
    return model


def _notify_callback(callback_url, payload):
    """推理完成后 POST 回调；回调是异步通知，失败记录 ERROR 日志但不改变任务结果（结果以任务状态为准）。"""
    if not callback_url:
        return False
    import requests
    try:
        response = requests.post(callback_url, json=payload, timeout=10, verify=False)
    except requests.exceptions.RequestException as e:
        LOG.error('aihub 异步回调 %s 失败: %s', callback_url, e)
        return False
    if response.status_code >= 400:
        LOG.error('aihub 异步回调 %s 返回 HTTP %s', callback_url, response.status_code)
        return False
    return True


@celery_app.task(bind=True, name='aihub.inference')
def inference_task(self, params, callback_url=None):
    if not self.request.is_eager:
        self.update_state(state='PROCESSING')
    task_id = self.request.id
    try:
        from cubestudio.aihub.web.server import run_model_inference
        model = get_model()
        result = run_model_inference(
            model, params,
            base_url=os.getenv('AIHUB_PUBLIC_URL', ''),
            app_dir=os.getenv('AIHUB_APP_DIR') or os.getcwd())
        payload = {'status': 0, 'result': result}
        _notify_callback(callback_url, {'task_id': task_id, 'state': 'SUCCESS', 'result': payload})
        return payload
    except Exception as e:
        LOG.exception('aihub 异步推理任务失败: %s', e)
        _notify_callback(callback_url, {'task_id': task_id, 'state': 'FAILURE', 'error': str(e)})
        raise


def submit_inference(params, callback_url=None):
    if not is_enabled():
        raise RuntimeError('未配置 REDIS_URL，异步推理接口未启用')
    async_result = inference_task.apply_async(
        kwargs={'params': params, 'callback_url': callback_url}, queue=queue_name())
    return async_result.id


def query_tasks(task_ids):
    from celery.result import AsyncResult
    out = []
    for task_id in task_ids:
        async_result = AsyncResult(task_id, app=celery_app)
        state = async_result.state
        item = {'task_id': task_id, 'state': state}
        if state == 'SUCCESS':
            item['result'] = async_result.result
        elif state == 'FAILURE':
            item['error'] = str(async_result.info)
        out.append(item)
    return out


def cancel_tasks(task_ids):
    """仅非终态（SUCCESS/FAILURE 之外）任务可取消；返回 (已取消, 无法取消)。"""
    from celery.result import AsyncResult
    cancelled, rejected = [], []
    for task_id in task_ids:
        state = AsyncResult(task_id, app=celery_app).state
        if state in ('SUCCESS', 'FAILURE'):
            rejected.append(task_id)
        else:
            celery_app.control.revoke(task_id, terminate=True)
            cancelled.append(task_id)
    return cancelled, rejected


def start_worker():
    """拉起消费本应用队列的 Celery worker 子进程（AIHub 运行时容器内后台执行）。"""
    cmd = [sys.executable, '-m', 'celery', '-A', 'cubestudio.aihub.web.celery_app',
           'worker', '-Q', queue_name(), '--loglevel=info']
    env = dict(os.environ)
    env.setdefault('AIHUB_APP_DIR', os.getcwd())
    src_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    env['PYTHONPATH'] = os.pathsep.join([p for p in (src_root, env.get('PYTHONPATH', '')) if p])
    return subprocess.Popen(cmd, env=env)
