# workspace 宿主机路径统一走 conf WORKSPACE_HOST_PATH（.env.local 可配），业务代码不再写死字面量
import importlib
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from unittest import mock

from myapp import app, conf

DEFAULT_WORKSPACE = '/data/k8s/kubeflow/pipeline/workspace'
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

# 读写 workspace 路径的业务代码：都应读 conf，不得出现写死的字面量
CONSUMER_FILES = [
    'myapp/project.py',
    'myapp/models/model_dataset.py',
    'myapp/models/model_train_model.py',
    'myapp/views/view_chat.py',
    'myapp/utils/py/py_k8s.py',
]


class TestWorkspaceHostPathConfig(unittest.TestCase):
    """config 层：WORKSPACE_HOST_PATH 由环境变量注入，默认值保持上游路径。"""

    def _reload_config(self):
        import myapp.config as cfg
        importlib.reload(cfg)
        return cfg

    def test_config_reads_env(self):
        with mock.patch.dict(os.environ, {'WORKSPACE_HOST_PATH': '/srv/shared/ws'}):
            cfg = self._reload_config()
            self.assertEqual(cfg.WORKSPACE_HOST_PATH, '/srv/shared/ws')
            self.assertEqual(cfg.CHECK_WORKSPACE_SIZE[0], '/srv/shared/ws')
        self._reload_config()

    def test_config_default_without_env(self):
        with mock.patch.dict(os.environ):
            os.environ.pop('WORKSPACE_HOST_PATH', None)
            cfg = self._reload_config()
            self.assertEqual(cfg.WORKSPACE_HOST_PATH, DEFAULT_WORKSPACE)
            self.assertEqual(cfg.CHECK_WORKSPACE_SIZE[0], DEFAULT_WORKSPACE)
        self._reload_config()

    def test_overlay_config_matches(self):
        # k8s 部署用 overlays 里的 config.py 覆盖镜像内的同名文件，两处必须同步
        with open(os.path.join(REPO_ROOT, 'install/kubernetes/cube/overlays/config/config.py'), encoding='utf-8') as f:
            text = f.read()
        self.assertIn("WORKSPACE_HOST_PATH = os.getenv('WORKSPACE_HOST_PATH', '%s')" % DEFAULT_WORKSPACE, text)


class TestWorkspaceHostPathConsumers(unittest.TestCase):
    """业务代码：按 conf 里的 workspace 路径定位用户文件。"""

    def test_dataset_path_html_uses_configured_workspace(self):
        from myapp.models.model_dataset import Dataset
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'alice'))
            open(os.path.join(tmp, 'alice', 'data.csv'), 'w').close()
            dataset = Dataset(path='/mnt/alice/data.csv')
            with mock.patch.dict(conf, {'WORKSPACE_HOST_PATH': tmp}), app.test_request_context():
                html = dataset.path_html
            self.assertIn('/static//mnt/alice/data.csv', html)

    def test_train_model_deploy_uses_configured_workspace(self):
        from myapp.models.model_train_model import Training_Model
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'alice'))
            open(os.path.join(tmp, 'alice', 'model.pt'), 'w').close()
            model = Training_Model(path='/mnt/alice/model.pt')
            with mock.patch.dict(conf, {'WORKSPACE_HOST_PATH': tmp}), app.app_context():
                html = model.deploy
            self.assertIn('/training_model_modelview/api/download/', html)

    def test_consumers_do_not_hardcode_workspace_path(self):
        for rel in CONSUMER_FILES:
            with open(os.path.join(REPO_ROOT, rel), encoding='utf-8') as f:
                text = f.read()
            self.assertNotIn(DEFAULT_WORKSPACE, text, rel)


if __name__ == '__main__':
    unittest.main()
