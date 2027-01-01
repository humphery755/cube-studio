"""WP-G 镜像族静态守卫与 ml-server 纯函数行为测试。

不在批次内构建镜像：验收口径=构建脚本正确性（bash -n + 静态断言）+ ml-server 配置解析纯函数。
运行：.venv/bin/python myapp/tests/admin/test_image_recipes.py
"""
import importlib.util
import os
import re
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
IMAGES = os.path.join(ROOT, 'images')


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


def _load_ml_server():
    path = os.path.join(IMAGES, 'serving', 'ml', 'server.py')
    spec = importlib.util.spec_from_file_location('ml_server_recipe', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestMlServerRecipe(unittest.TestCase):
    """L63-8：ml-server 配方齐全、OSS 运行时集成、入口契约与端口 80。"""

    def setUp(self):
        self.dockerfile = _read('images', 'serving', 'ml', 'Dockerfile')
        self.requirements = _read('images', 'serving', 'ml', 'requirements.txt')
        self.build_sh = _read('images', 'serving', 'ml', 'build.sh')
        self.readme = _read('images', 'serving', 'ml', 'README.md')
        self.server = _read('images', 'serving', 'ml', 'server.py')

    def test_recipes_exist(self):
        for name in ('Dockerfile', 'server.py', 'requirements.txt', 'build.sh', 'README.md'):
            self.assertTrue(os.path.isfile(os.path.join(IMAGES, 'serving', 'ml', name)),
                            '缺少 ml-server 配方文件 %s' % name)

    def test_oss_runtime_dependencies_in_requirements(self):
        # 选定 Seldon MLServer（sklearn/xgboost 运行时）+ pypmml（PMML）
        for pkg in ('mlserver', 'mlserver-sklearn', 'mlserver-xgboost', 'pypmml'):
            self.assertRegex(self.requirements, r'(?m)^%s[=<>~]' % re.escape(pkg))
        self.assertIn('flask', self.requirements.lower())

    def test_dockerfile_based_on_official_python_and_exposes_80(self):
        self.assertRegex(self.dockerfile, r'(?m)^FROM python:')
        self.assertIn('requirements.txt', self.dockerfile)
        self.assertIn('server.py', self.dockerfile)
        self.assertRegex(self.dockerfile, r'(?m)^EXPOSE 80\s*$')
        self.assertIn('--config_path', self.dockerfile)
        self.assertIn('/config/config.json', self.dockerfile)

    def test_server_entrypoint_and_default_port(self):
        self.assertIn('--config_path', self.server)
        self.assertRegex(self.server, r'(?m)^DEFAULT_PORT = 80$')
        self.assertIn('CONFIG_PATH', self.server)
        self.assertIn('CONFIG_PATH', self.readme)

    def test_endpoints_match_official_contract(self):
        for route in ('/v1/models/<name>/metadata', '/v1/models/<name>/predict',
                      '/v1/models/<name>/versions/<version>/metadata',
                      '/v1/models/<name>/versions/<version>/predict'):
            self.assertIn(route, self.server)
        self.assertIn('model not exist', self.server)
        self.assertIn("'y'", self.server)
        self.assertIn("'score'", self.server)

    def test_build_sh_conventions(self):
        self.assertIn('hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}', self.build_sh)
        self.assertIn('cd "$(dirname "$0")"', self.build_sh)
        self.assertIn('docker build --network=host', self.build_sh)
        self.assertIn('ml-server:$tag', self.build_sh)
        self.assertIn('20270101', self.build_sh)
        self.assertIn('PUSH', self.build_sh)

    def test_readme_documents_selection_and_tag(self):
        self.assertIn('ml-server:20270101', self.readme)
        self.assertIn('MLServer', self.readme)
        self.assertIn('Apache-2.0', self.readme)


class TestMlServerConfigFunctions(unittest.TestCase):
    """ml-server server.py 纯函数行为（不依赖 flask/mlserver/pypmml）。"""

    @classmethod
    def setUpClass(cls):
        cls.srv = _load_ml_server()

    def test_parse_args_config_path(self):
        args = self.srv.parse_args(['--config_path', '/config/config.json'])
        self.assertEqual(args.config_path, '/config/config.json')
        self.assertIsNone(args.port)

    def test_resolve_port_defaults_to_80(self):
        old = os.environ.pop('PORT', None)
        try:
            self.assertEqual(self.srv.resolve_port(None, None), 80)
            self.assertEqual(self.srv.resolve_port(None, 8080), 8080)
            self.assertEqual(self.srv.resolve_port(9000, 8080), 9000)
        finally:
            if old is not None:
                os.environ['PORT'] = old

    def test_normalize_official_list_config(self):
        raw = [
            {
                'name': 'my_model', 'model_path': '/models/m.pkl', 'framework': 'sklearn',
                'version': '20231001', 'enable': True,
                'input': [{'name': 'key1', 'type': 'int'},
                          {'name': 'key2', 'type': 'enum', 'choices': [0, 1]},
                          {'name': 'key3', 'type': 'float'}],
                'output': [{'name': 'y', 'type': 'enum', 'choices': [0, 1]}],
            },
            {'name': 'r_model', 'model_path': '/models/r.pmml', 'framework': 'r', 'version': '1'},
            {'name': 'xgb_model', 'model_path': '/models/x.model', 'framework': 'xgb', 'version': '1'},
        ]
        models, port = self.srv.normalize_config(raw)
        self.assertIsNone(port)
        self.assertEqual([m['framework'] for m in models], ['sklearn', 'pmml', 'xgboost'])
        self.assertEqual(models[0]['version'], '20231001')
        self.assertEqual(len(models[0]['input']), 3)

    def test_normalize_single_model_dict_with_port_and_model_type(self):
        raw = {'model_name': 'm', 'model_path': '/m.model', 'model_type': 'xgboost', 'port': 8081}
        models, port = self.srv.normalize_config(raw)
        self.assertEqual(port, 8081)
        self.assertEqual(models[0]['name'], 'm')
        self.assertEqual(models[0]['framework'], 'xgboost')

    def test_normalize_rejects_unknown_framework(self):
        with self.assertRaises(ValueError):
            self.srv.normalize_config([{'name': 'm', 'model_path': '/m', 'framework': 'tensorflow'}])
        with self.assertRaises(ValueError):
            self.srv.normalize_config([{'name': 'm', 'framework': 'sklearn'}])

    def test_find_model_version_and_enable(self):
        models, _ = self.srv.normalize_config([
            {'name': 'm', 'model_path': '/m.pkl', 'framework': 'sklearn', 'version': 'v1'},
            {'name': 'm', 'model_path': '/m2.pkl', 'framework': 'sklearn', 'version': 'v2'},
            {'name': 'off', 'model_path': '/o.pkl', 'framework': 'sklearn', 'enable': False},
        ])
        self.assertEqual(self.srv.find_model(models, 'm', 'v2')['model_path'], '/m2.pkl')
        self.assertEqual(self.srv.find_model(models, 'm')['version'], 'v1')
        self.assertIsNone(self.srv.find_model(models, 'off'))
        self.assertIsNotNone(self.srv.find_model(models, 'off', include_disabled=True))

    def test_build_instances_casts_by_schema(self):
        schema = [
            {'name': 'key1', 'type': 'int'},
            {'name': 'key2', 'type': 'enum', 'choices': [0, 1, 2]},
            {'name': 'key3', 'type': 'float'},
        ]
        rows = self.srv.build_instances(
            {'instances': [{'key1': 30, 'key2': 1, 'key3': -1.8}]}, schema)
        self.assertEqual(rows, [{'key1': 30, 'key2': 1, 'key3': -1.8}])
        self.assertIsInstance(rows[0]['key1'], int)
        self.assertIsInstance(rows[0]['key3'], float)

    def test_build_instances_rejects_bad_enum_and_missing_field(self):
        schema = [{'name': 'k', 'type': 'enum', 'choices': [0, 1]}]
        with self.assertRaises(ValueError):
            self.srv.build_instances([{'k': 9}], schema)
        with self.assertRaises(ValueError):
            self.srv.build_instances([{}], schema)

    def test_build_instances_unwraps_list_form_and_rejects_empty(self):
        rows = self.srv.build_instances([[1, 2]], [
            {'name': 'a', 'type': 'int'}, {'name': 'b', 'type': 'int'}])
        self.assertEqual(rows, [{'a': 1, 'b': 2}])
        with self.assertRaises(ValueError):
            self.srv.build_instances(None, [])

    def test_resolve_model_path_local_and_bad_scheme(self):
        self.assertEqual(self.srv.resolve_model_path('/models/a.pkl'), '/models/a.pkl')
        with self.assertRaises(ValueError):
            self.srv.resolve_model_path('s3://bucket/a.pkl')


class TestMultiEnvNotebookRecipes(unittest.TestCase):
    """L48-9：多环境 notebook 配方基于成熟官方基础镜像 + 矩阵构建。"""

    RECIPES = {
        'Dockerfile-r': r'quay\.io/jupyter/r-notebook',
        'Dockerfile-julia': r'julia:',
        'Dockerfile-py27': r'python:2\.7-slim',
        'Dockerfile-py36': r'python:3\.6-slim',
        'Dockerfile-py37': r'python:3\.7-slim',
        'Dockerfile-py38': r'python:3\.8-slim',
        'Dockerfile-py39': r'python:3\.9-slim',
        'Dockerfile-py310': r'python:3\.10-slim',
        'Dockerfile-cubestudio-env': r'quay\.io/jupyter/minimal-notebook',
    }

    def test_all_recipe_files_exist_with_official_bases(self):
        for dockerfile, base_re in self.RECIPES.items():
            path = os.path.join(IMAGES, 'jupyter-notebook', dockerfile)
            self.assertTrue(os.path.isfile(path), '缺少 notebook 配方 %s' % dockerfile)
            content = _read('images', 'jupyter-notebook', dockerfile)
            self.assertRegex(content, r'(?m)^ARG BASE_IMAGE=')
            self.assertRegex(content, base_re)
            self.assertRegex(content, r'(?m)^FROM \$\{BASE_IMAGE\}')
            self.assertIn('init.sh', content)
            self.assertIn('examples', content)

    def test_julia_recipe_uses_ijulia(self):
        content = _read('images', 'jupyter-notebook', 'Dockerfile-julia')
        self.assertIn('Pkg.add("IJulia")', content)

    def test_cubestudio_env_multikernel_and_platform_env(self):
        content = _read('images', 'jupyter-notebook', 'Dockerfile-cubestudio-env')
        self.assertIn('PYTHON_KERNELS', content)
        self.assertIn('conda create', content)
        self.assertIn('ipykernel install', content)
        self.assertIn('cube-studio', content)

    def test_python_recipes_install_jupyter_not_compile_python(self):
        for ver in ('27', '36', '37', '38', '39', '310'):
            content = _read('images', 'jupyter-notebook', 'Dockerfile-py%s' % ver)
            # Python 2.7 无 JupyterLab 可用版本，使用 notebook；3.6+ 两者都装
            if ver == '27':
                self.assertIn('notebook', content)
            else:
                self.assertIn('jupyterlab', content)
            self.assertIn('ipykernel', content)
            self.assertNotIn('Python-$VERSION', content)

    def test_build_matrix_has_loop_and_buildx(self):
        script = _read('images', 'jupyter-notebook', 'build-matrix.sh')
        self.assertIn('docker buildx build', script)
        self.assertIn('--platform', script)
        self.assertIn('linux/amd64,linux/arm64', script)
        self.assertRegex(script, r'(?m)^for spec in "\$\{PYTHON_MATRIX\[@\]\}"')
        for dockerfile in self.RECIPES:
            self.assertIn(dockerfile, script)
        self.assertIn('--list', script)
        self.assertIn('cd "$(dirname "$0")"', script)
        self.assertIn('HUBHOST', script)

    def test_build_matrix_list_output(self):
        script = os.path.join(IMAGES, 'jupyter-notebook', 'build-matrix.sh')
        out = subprocess.run(['bash', script, '--list'], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        for tag in ('jupyter-r-20270101', 'jupyter-julia-20270101', 'jupyter-py27-20270101',
                    'jupyter-py310-20270101', 'jupyter-cubestudio-env-20270101'):
            self.assertIn(tag, out.stdout)


class TestUbuntuGpuMatrix(unittest.TestCase):
    """L68-1：python × cuda 基础镜像矩阵复用既有 Dockerfile。"""

    def setUp(self):
        self.script = _read('images', 'ubuntu-gpu', 'build-matrix.sh')

    def test_reuses_existing_dockerfiles(self):
        self.assertIn('cuda/Dockerfile', self.script)
        self.assertIn('cuda/python/Dockerfile', self.script)
        self.assertIn('PYTHON_VERSION', self.script)
        self.assertIn('CUDA_MATRIX', self.script)
        self.assertRegex(self.script, r'(?m)^for spec in "\$\{CUDA_MATRIX\[@\]\}"')

    def test_uses_buildx_and_platforms(self):
        self.assertIn('docker buildx build', self.script)
        self.assertIn('linux/amd64,linux/arm64', self.script)
        self.assertIn('--build-arg FROM_IMAGES=', self.script)

    def test_matrix_lists_cuda_and_python_tags(self):
        script = os.path.join(IMAGES, 'ubuntu-gpu', 'build-matrix.sh')
        out = subprocess.run(['bash', script, '--list'], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        for tag in ('ubuntu-gpu:cuda11.8.0-cudnn8', 'ubuntu-gpu:cuda11.8.0-cudnn8-python3.9',
                    'ubuntu-gpu:cuda12.1.0-cudnn8-python3.11',
                    'ubuntu-gpu:cuda12.6.3-cudnn9-python3.10'):
            self.assertIn(tag, out.stdout)


class TestArm64Recipes(unittest.TestCase):
    """L33-1：ARM 多架构源文件、device-plugin 构建与 buildx 平台路径。"""

    def test_arm64_ubuntu_ports_sources(self):
        content = _read('images', 'sources.list-ubuntu20.04.arm64')
        self.assertIn('ubuntu-ports', content)
        self.assertIn('focal', content)
        self.assertIn('arm64', content)

    def test_device_plugin_arm64_dockerfile(self):
        content = _read('install', 'kubernetes', 'gpu', 'Dockerfile-arm64')
        self.assertIn('k8s-device-plugin', content)
        self.assertIn('GOARCH=${TARGETARCH}', content)
        self.assertRegex(content, r'(?m)^ARG TARGETARCH=arm64$')
        self.assertIn('arm64', content)

    def test_build_sh_multi_arch_buildx(self):
        for script_path in (
            ('images', 'jupyter-notebook', 'build.sh'),
            ('images', 'nni', 'build.sh'),
            ('images', 'theia', 'build.sh'),
        ):
            script = _read(*script_path)
            self.assertIn('MULTI_ARCH', script, '%s 缺 MULTI_ARCH 开关' % '/'.join(script_path))
            self.assertIn('docker buildx build', script)
            self.assertIn('linux/amd64,linux/arm64', script)
            self.assertIn('--platform', script)
            self.assertIn('cd "$(dirname "$0")"', script)

    def test_readme_multi_arch_tag_convention(self):
        readme = _read('images', 'README.md')
        self.assertIn('-amd64', readme)
        self.assertIn('-arm64', readme)
        self.assertIn('manifest', readme)
        self.assertIn('sources.list-ubuntu20.04.arm64', readme)
        self.assertIn('Dockerfile-arm64', readme)


class TestBrandBuildScript(unittest.TestCase):
    """DOC-10：品牌化前端一键构建脚本。"""

    def test_dev_common_build_sh(self):
        path = os.path.join(ROOT, 'dev', 'common', 'build.sh')
        self.assertTrue(os.path.isfile(path))
        script = _read('dev', 'common', 'build.sh')
        self.assertIn('hubhost=${HUBHOST:-ccr.ccs.tencentyun.com/cube-studio}', script)
        self.assertIn('cd "$(dirname "$0")"', script)
        self.assertIn('docker build --network=host', script)
        self.assertIn('docker buildx build', script)
        self.assertIn('BASE_IMAGE', script)
        self.assertIn('PUSH', script)
        self.assertIn('-f Dockerfile', script)


class TestImagesReadmeCoverage(unittest.TestCase):
    """images/README.md 含全部新配方条目。"""

    def setUp(self):
        self.readme = _read('images', 'README.md')

    def test_new_recipe_entries_present(self):
        for token in ('images/serving/ml', 'ml-server:20270101', 'build-matrix.sh',
                      'Dockerfile-r', 'Dockerfile-julia', 'Dockerfile-py27', 'Dockerfile-py36',
                      'Dockerfile-py37', 'Dockerfile-py38', 'Dockerfile-py39', 'Dockerfile-py310',
                      'Dockerfile-cubestudio-env', 'ubuntu-gpu/build-matrix.sh',
                      'sources.list-ubuntu20.04.arm64', 'Dockerfile-arm64',
                      'dev/common/build.sh'):
            self.assertIn(token, self.readme, 'README 缺条目 %s' % token)


class TestShellSyntax(unittest.TestCase):
    """全部镜像构建脚本通过 bash -n 语法校验。"""

    SCRIPTS = (
        ('images', 'serving', 'ml', 'build.sh'),
        ('images', 'jupyter-notebook', 'build.sh'),
        ('images', 'jupyter-notebook', 'build-matrix.sh'),
        ('images', 'ubuntu-gpu', 'build.sh'),
        ('images', 'ubuntu-gpu', 'build-matrix.sh'),
        ('images', 'nni', 'build.sh'),
        ('images', 'theia', 'build.sh'),
        ('dev', 'common', 'build.sh'),
    )

    def test_bash_dash_n(self):
        for parts in self.SCRIPTS:
            path = os.path.join(ROOT, *parts)
            result = subprocess.run(['bash', '-n', path], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0,
                             '%s 语法错误: %s' % ('/'.join(parts), result.stderr))


if __name__ == '__main__':
    unittest.main()
