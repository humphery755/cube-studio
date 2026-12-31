"""k8s overlay configmap 覆盖文件与镜像源的同步守卫。

configmap `kubeflow-dashboard-config` 以 subPath 覆盖镜像内 /home/myapp/myapp/{config.py,project.py}
与 /entrypoint.sh（install/kubernetes/cube/base/deploy-*.yaml），overlay 版本漂移会让 prod 跑旧配置。
这里钉死「overlay == 镜像源 + overlay-only 标记块」；不一致时执行
`python install/kubernetes/cube/overlays/sync_config.py` 同步。
"""
import ast
import importlib.util
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
OVERLAY_DIR = REPO / 'install' / 'kubernetes' / 'cube' / 'overlays' / 'config'
SYNC_SCRIPT = REPO / 'install' / 'kubernetes' / 'cube' / 'overlays' / 'sync_config.py'
MAIN_CONFIG = REPO / 'myapp' / 'config.py'
MAIN_PROJECT = REPO / 'myapp' / 'project.py'
IMAGE_ENTRYPOINT = REPO / 'install' / 'docker' / 'entrypoint.sh'
SYNC_HINT = '先执行 python install/kubernetes/cube/overlays/sync_config.py 同步'


def _load_sync():
    spec = importlib.util.spec_from_file_location('sync_overlay_config', SYNC_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _module_level_names(path):
    tree = ast.parse(path.read_text(encoding='utf-8'))
    names = set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.add(target.id)
    return names


class TestK8sOverlayConfigSync(unittest.TestCase):

    def test_project_py_matches_image_source(self):
        self.assertEqual(
            (OVERLAY_DIR / 'project.py').read_bytes(), MAIN_PROJECT.read_bytes(),
            'overlays/config/project.py 与 myapp/project.py 不一致，' + SYNC_HINT)

    def test_entrypoint_matches_image_source(self):
        self.assertEqual(
            (OVERLAY_DIR / 'entrypoint.sh').read_bytes(), IMAGE_ENTRYPOINT.read_bytes(),
            'overlays/config/entrypoint.sh 与 install/docker/entrypoint.sh 不一致，' + SYNC_HINT)

    def test_config_py_is_image_source_with_overlay_blocks(self):
        sync = _load_sync()
        overlay_text = (OVERLAY_DIR / 'config.py').read_text(encoding='utf-8')
        expected = sync.build_overlay_config(
            MAIN_CONFIG.read_text(encoding='utf-8'), sync.extract_overlay_blocks(overlay_text))
        self.assertEqual(
            overlay_text, expected,
            'overlays/config/config.py 与 myapp/config.py（保留 overlay-only 标记块）不一致，' + SYNC_HINT)

    def test_overlay_config_compiles_and_covers_main_keys(self):
        overlay_text = (OVERLAY_DIR / 'config.py').read_text(encoding='utf-8')
        compile(overlay_text, str(OVERLAY_DIR / 'config.py'), 'exec')
        main_names = {name for name in _module_level_names(MAIN_CONFIG) if name.isupper()}
        overlay_names = {name for name in _module_level_names(OVERLAY_DIR / 'config.py') if name.isupper()}
        self.assertEqual(sorted(main_names - overlay_names), [],
                         'overlay config.py 缺少主配置键，' + SYNC_HINT)


if __name__ == '__main__':
    unittest.main()
