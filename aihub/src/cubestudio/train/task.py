"""训练/开发/推理资源对象：Project / Job_Template / Pipeline / Task / Notebook / InferenceService。

每个对象的 path 与服务端 route_base 对应（见文档「SDK 对象与服务端接口对照表」）：
- Project / Job_Template / Pipeline / Task / InferenceService / TrainModel / Workflow / Images / Repository：/*_modelview/api
- Notebook：/notebook_modelview/sdk（reset 动作 /reset/<id>）
- MyUser / User：/users/api
"""
import json
import time
import urllib.parse

from cubestudio.request import model_client
from cubestudio.request.model import Model
from cubestudio.request.model_client import ApiError


class Project(Model):
    path = '/project_modelview/api'
    identity = ('name',)


class Job_Template(Model):
    path = '/job_template_modelview/api'
    identity = ('name',)


class Images(Model):
    path = '/images_modelview/api'
    identity = ('name',)


class Repository(Model):
    path = '/repository_modelview/api'
    identity = ('name',)


class Workflow(Model):
    path = '/workflow_modelview/api'
    identity = ('name',)


class TrainModel(Model):
    path = '/training_model_modelview/api'
    identity = ('name', 'version')


class MyUser(Model):
    path = '/users/api'
    identity = ('username',)


class User(Model):
    path = '/users/api'
    identity = ('username',)


class Pipeline(Model):
    path = '/pipeline_modelview/api'
    identity = ('name',)

    def run(self):
        """运行任务流：GET /pipeline_modelview/api/run_pipeline/<id>。"""
        return self.client._action('/run_pipeline/%s' % self.id)


class Task(Model):
    path = '/task_modelview/api'
    identity = ('pipeline', 'name')

    def run(self):
        """启动任务：GET /task_modelview/api/run/<id>。"""
        return self.client._action('/run/%s' % self.id)

    def stop(self):
        """关闭任务：GET /task_modelview/api/clear/<id>。"""
        return self.client._action('/clear/%s' % self.id)

    def _read_pod_log(self):
        """解析 /log/<id> 的 302 到 /k8s/web/log/<cluster>/<ns>/<pod>[/<container>]，读 pod 纯文本日志。"""
        response = model_client.request_raw('GET', self.path + '/log/%s' % self.id, allow_redirects=False)
        if response.status_code >= 400:
            raise ApiError('查询任务日志失败 HTTP %s' % response.status_code, response.status_code)
        location = response.headers.get('Location', '') if 300 <= response.status_code < 400 else ''
        parts = [part for part in urllib.parse.urlparse(location).path.split('/') if part]
        if len(parts) < 6 or parts[:3] != ['k8s', 'web', 'log']:
            return None
        cluster, namespace, pod = parts[3], parts[4], parts[5]
        container = parts[6] if len(parts) > 6 else None
        read_path = '/k8s/read/log/%s/%s/%s' % (cluster, namespace, pod)
        if container:
            read_path += '/' + container
        log_response = model_client.request_raw('GET', read_path)
        if log_response.status_code >= 400:
            raise ApiError('读取 pod 日志失败 HTTP %s' % log_response.status_code, log_response.status_code)
        return str(log_response.text)

    def log(self, follow=False, interval=2, stable_rounds=3, timeout=600):
        """打印任务运行日志；follow=True 持续轮询直至容器日志不再增长。"""
        deadline = time.time() + timeout
        printed = 0
        stable = 0
        while True:
            text = self._read_pod_log()
            if text is None:
                if not follow:
                    raise RuntimeError('未检测到任务 %s 正在运行的容器' % self.name)
                if time.time() > deadline:
                    raise TimeoutError('等待任务 %s 容器启动超时' % self.name)
                time.sleep(interval)
                continue
            if len(text) > printed:
                print(text[printed:], end='', flush=True)
                printed = len(text)
                stable = 0
            else:
                stable += 1
            if not follow or stable >= stable_rounds:
                return text
            if time.time() > deadline:
                raise TimeoutError('跟踪任务 %s 日志超时' % self.name)
            time.sleep(interval)


class Notebook(Model):
    path = '/notebook_modelview/sdk'
    identity = ('name',)

    @property
    def notebook_url(self):
        expand = json.loads(self.expand) if self.expand else {}
        root = str(expand.get('root', '') or '').lstrip('/')
        host = model_client.get_host()
        if root:
            return '%s/notebook/jupyter/%s/lab/tree/%s' % (host, self.name, root)
        return '%s/notebook/jupyter/%s/lab' % (host, self.name)

    def reset(self, wait=True, timeout=600, interval=5):
        """重置并启动 Notebook（/reset/<id>）；wait=True 时等待 Running 后打印 JupyterLab 地址。"""
        self.client._action('/reset/%s' % self.id)
        if not wait:
            return None
        deadline = time.time() + timeout
        while True:
            current = self.client.show(self.id)
            if 'Running' in str(getattr(current, 'status', '') or ''):
                self._update_data(current._data)
                break
            if time.time() > deadline:
                raise TimeoutError('等待 Notebook %s 启动超时' % self.name)
            time.sleep(interval)
        url = self.notebook_url
        print(url)
        return url


class InferenceService(Model):
    path = '/inferenceservice_modelview/api'
    identity = ('model_name', 'model_version')

    def deploy(self, stag='prod'):
        """部署推理服务：GET /inferenceservice_modelview/api/deploy/<stag>/<id>。"""
        return self.client._action('/deploy/%s/%s' % (stag, self.id))

    def clear(self):
        """清理推理服务：GET /inferenceservice_modelview/api/clear/<id>。"""
        return self.client._action('/clear/%s' % self.id)
