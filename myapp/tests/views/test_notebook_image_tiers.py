import os
import unittest

# 镜像层条目（G4-5/6/7/8）不在批次内构建镜像，验收口径=构建脚本正确性+单测（同 M6 口径）。
_BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'images')


def _read(*parts):
    with open(os.path.join(_BASE, *parts), encoding='utf-8') as f:
        return f.read()


class TestCondaImagePlugins(unittest.TestCase):
    """G4-5：Dockerfile-ubuntu-conda 恢复插件安装行 + 中文语言包。"""

    def setUp(self):
        self.dockerfile = _read('jupyter-notebook', 'Dockerfile-ubuntu-conda')

    def test_jupyterlab_git_plugin_restored(self):
        self.assertRegex(self.dockerfile, r'(?m)^RUN pip install.*jupyterlab-git')

    def test_system_monitor_plugin_restored(self):
        self.assertRegex(self.dockerfile, r'(?m)^RUN pip install.*jupyterlab-system-monitor')

    def test_zh_cn_language_pack_installed(self):
        self.assertRegex(self.dockerfile, r'(?m)^RUN pip install.*jupyterlab-language-pack-zh-CN')

    def test_install_line_uncommented(self):
        # 恢复=安装行不再被注释（验证真实 RUN 行存在而非仅注释提及）
        self.assertRegex(self.dockerfile, r'(?m)^\s*RUN\s+pip (?:install|3 install)[^\n]*jupyterlab-git')


class TestClaudeImageTier(unittest.TestCase):
    """G4-6：可选镜像档 jupyter-conda-claude（claude-code CLI，npm 国内镜像）。"""

    def setUp(self):
        self.dockerfile = _read('jupyter-notebook', 'Dockerfile-claude')

    def test_dockerfile_exists_with_claude_cli_install(self):
        self.assertIn('@anthropic-ai/claude-code', self.dockerfile)

    def test_npm_uses_cn_mirror(self):
        self.assertIn('registry.npmmirror.com', self.dockerfile)

    def test_based_on_conda_notebook_tier(self):
        # 叠加在 conda 档 notebook 镜像之上（ARG BASE_IMAGE 默认值指向 conda 档）
        self.assertRegex(self.dockerfile, r'(?m)^ARG BASE_IMAGE=.*notebook:.*conda')

    def test_base_url_wiring_documented(self):
        # README 给 ANTHROPIC_BASE_URL 指向平台 vllm 服务的接入示例
        readme = _read('jupyter-notebook', 'readme-claude.md')
        self.assertIn('ANTHROPIC_BASE_URL', readme)
        self.assertIn('vllm', readme)

    def test_build_sh_has_claude_tier(self):
        build_sh = _read('jupyter-notebook', 'build.sh')
        self.assertIn('jupyter-conda-claude', build_sh)
        self.assertIn('Dockerfile-claude', build_sh)


class TestBigdataImageClients(unittest.TestCase):
    """G4-7：bigdata Dockerfile 补 hadoop/hive 客户端二进制（版本参数化）+ Python 依赖。"""

    def setUp(self):
        self.dockerfile = _read('jupyter-notebook', 'bigdata', 'Dockerfile')

    def test_hadoop_version_parametrized(self):
        self.assertRegex(self.dockerfile, r'(?m)^ARG HADOOP_VERSION=')

    def test_hive_version_parametrized(self):
        self.assertRegex(self.dockerfile, r'(?m)^ARG HIVE_VERSION=')

    def test_hadoop_client_binary_installed(self):
        self.assertRegex(self.dockerfile, r'hadoop-\$\{HADOOP_VERSION\}')

    def test_hive_client_binary_installed(self):
        self.assertRegex(self.dockerfile, r'apache-hive-\$\{HIVE_VERSION\}')

    def test_python_clients_installed(self):
        for pkg in ('pyhive', 'impyla', 'hdfs'):
            self.assertRegex(self.dockerfile, r'(?m)^RUN pip install.*\b%s\b' % pkg)

    def test_env_limited_annotation_present(self):
        # 环境受限档注记：验证需真实 Hadoop/Hive 集群
        self.assertIn('环境受限', self.dockerfile)


class TestDomesticComputeNote(unittest.TestCase):
    """G4-8：images/README 补国产算力段。"""

    def setUp(self):
        self.readme = _read('README.md')

    def test_ascend_section_references_gpu_resource_map(self):
        self.assertIn('昇腾', self.readme)
        self.assertIn('GPU_RESOURCE_MAP', self.readme)
        self.assertIn('huawei.com/Ascend910', self.readme)

    def test_dcu_muxi_placeholder_recorded(self):
        self.assertIn('海光 DCU', self.readme)
        self.assertIn('沐曦', self.readme)
        self.assertIn('环境受限', self.readme)


if __name__ == '__main__':
    unittest.main()