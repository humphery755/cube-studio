"""M7 推理示例种子契约测试：init-pipeline 示例流水线 + init-chat llm_url 指向 + init-aihub vllm 镜像。

断言「改后 JSON 与 DB 行为一致」：init 流程 apply_chat_seed 应用 qwen/chatglm4 的 force_update
条目后，chat 行 llm_url 必须等于示例流水线实际部署的服务名（deploy-service 的 model_name +
项目组服务命名空间）。直接按文件执行：.venv/bin/python myapp/tests/admin/test_llm_example_seeds.py
"""
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(ROOT, 'tests'))
from phase1_env import ensure_mysql_service
ensure_mysql_service()

INIT_DIR = os.path.join(HERE, '..', '..', 'init')
PIPELINE_JSON = os.path.join(INIT_DIR, 'init-pipeline.json')
CHAT_JSON = os.path.join(INIT_DIR, 'init-chat.json')
AIHUB_JSON = os.path.join(INIT_DIR, 'init-aihub.json')
JOB_TEMPLATE_JSON = os.path.join(INIT_DIR, 'init-job-template.json')

VLLM_IMAGE = 'vllm/vllm-openai:v0.8.5.post1'
# 示例流水线 → 实际部署服务名（deploy-service --model_name）→ chat llm_url
EXAMPLE_MODELS = {
    'qwen2-example': {'model_name': 'qwen2-7b', 'chat_name': 'qwen'},
    'chatglm4-example': {'model_name': 'chatglm4-9b', 'chat_name': 'chatglm4'},
    'deepseek-example': {'model_name': 'deepseek-7b', 'chat_name': None},  # deepseek 场景走官方 API
}
SERVICE_NAMESPACE = 'service'


def load(path):
    return json.load(open(path, encoding='utf-8'))


class PipelineSeedTest(unittest.TestCase):
    """init-pipeline.json 示例流水线契约。"""

    @classmethod
    def setUpClass(cls):
        cls.pipelines = load(PIPELINE_JSON)
        cls.templates = load(JOB_TEMPLATE_JSON)

    def test_three_example_pipelines_exist(self):
        for name in EXAMPLE_MODELS:
            self.assertIn(name, self.pipelines, '缺示例流水线 %s' % name)

    def test_structure_model_download_then_deploy_vllm(self):
        for name in EXAMPLE_MODELS:
            entry = self.pipelines[name]
            pipeline = entry['pipeline']
            self.assertEqual(pipeline['name'], name)
            self.assertEqual(pipeline['project'], 'public')
            dag = pipeline['dag_json']
            self.assertIn('download-model', dag)
            self.assertEqual(dag['deploy-service']['upstream'], ['download-model'],
                             '%s 的 dag 应为 download-model→deploy-service' % name)
            tasks = {t['name']: t for t in entry['tasks']}
            self.assertEqual(set(tasks), {'download-model', 'deploy-service'})
            self.assertEqual(tasks['download-model']['job_templete'], 'model-download')
            self.assertEqual(tasks['deploy-service']['job_templete'], 'deploy-service')
            deploy_args = tasks['deploy-service']['args']
            # vllm 枚举由批次 B1 落地，种子直接写 vllm 字符串
            self.assertEqual(deploy_args['--service_type'], 'vllm')
            self.assertEqual(deploy_args['--images'], VLLM_IMAGE)
            self.assertEqual(deploy_args['--ports'], '8000')
            self.assertEqual(deploy_args['--health'], '8000:/v1/models/')

    def test_task_templates_referenced_exist(self):
        # 流水线引用的 job_template 必须在 init-job-template.json 中（create_pipeline 缺模板时静默丢弃）
        for name in EXAMPLE_MODELS:
            for task in self.pipelines[name]['tasks']:
                self.assertIn(task['job_templete'], self.templates,
                              '%s 引用的模板 %s 不在 init-job-template.json' % (name, task['job_templete']))

    def test_deploy_model_name_matches_download_target(self):
        # deploy 的 model_name 与下载模型语义一致（vllm serve 的就是下载下来的模型目录）
        for name, spec in EXAMPLE_MODELS.items():
            tasks = {t['name']: t for t in self.pipelines[name]['tasks']}
            deploy_args = tasks['deploy-service']['args']
            self.assertEqual(deploy_args['--model_name'], spec['model_name'])
            download_args = tasks['download-model']['args']
            self.assertEqual(download_args['--from'], 'huggingface')
            self.assertTrue(download_args['--model_name'])
            self.assertEqual(download_args['--save_path'], deploy_args['--model_path'],
                             '%s 下载路径与部署路径不一致' % name)

    def test_dag_task_names_match_tasks(self):
        for name in EXAMPLE_MODELS:
            dag = self.pipelines[name]['pipeline']['dag_json']
            task_names = {t['name'] for t in self.pipelines[name]['tasks']}
            self.assertEqual(set(dag), task_names)


class ChatSeedContractTest(unittest.TestCase):
    """init-chat.json force_update 条目与示例服务名一致（mock init 流程断言 force_update 生效）。"""

    @classmethod
    def setUpClass(cls):
        cls.chats = load(CHAT_JSON)

    def _entry(self, name):
        for entry in self.chats:
            if entry.get('name') == name:
                return entry
        self.fail('init-chat.json 缺 %s 场景' % name)

    def test_qwen_chatglm4_force_update_entries(self):
        for chat_name in ('qwen', 'chatglm4'):
            entry = self._entry(chat_name)
            self.assertTrue(entry.get('force_update'),
                            '%s 场景改存量 llm_url 必须声明 force_update（add-only 种子语义）' % chat_name)

    def test_llm_url_points_to_example_deployed_service(self):
        for name, spec in EXAMPLE_MODELS.items():
            chat_name = spec['chat_name']
            if not chat_name:
                continue
            entry = self._entry(chat_name)
            expected = 'http://%s.%s:8000/v1/' % (spec['model_name'], SERVICE_NAMESPACE)
            self.assertEqual(entry['service_config']['llm_url'], expected,
                             '%s 场景 llm_url 应指向示例流水线 %s 部署的服务 %s' % (chat_name, name, expected))
            self.assertEqual(entry['service_config']['llm_data']['model'], spec['model_name'])

    def test_force_update_entry_applied_to_existing_row(self):
        """mock init 流程：既存 chat 行经 apply_chat_seed 刷种子后行为与 JSON 一致。"""
        from myapp.cli import apply_chat_seed

        for chat_name in ('qwen', 'chatglm4'):
            entry = self._entry(chat_name)
            existing = mock.Mock()  # 模拟 DB 既有行（占位 llm_url 的老场景）
            apply_chat_seed(existing, entry)
            applied = json.loads(existing.service_config)
            expected = 'http://%s.%s:8000/v1/' % (
                EXAMPLE_MODELS['qwen2-example' if chat_name == 'qwen' else 'chatglm4-example']['model_name'],
                SERVICE_NAMESPACE)
            self.assertEqual(applied['llm_url'], expected)
            self.assertEqual(applied['llm_data']['model'],
                             EXAMPLE_MODELS['qwen2-example' if chat_name == 'qwen' else 'chatglm4-example']['model_name'])

    def test_non_force_update_entries_absent_flag(self):
        # 其余场景保持 add-only 语义，不带 force_update（保护用户手工修改）
        forced = [e['name'] for e in self.chats if e.get('force_update')]
        self.assertEqual(sorted(forced), ['chatglm4', 'qwen'])


class AihubSeedTest(unittest.TestCase):
    """init-aihub.json 三卡片 images 补 vllm 镜像。"""

    @classmethod
    def setUpClass(cls):
        cls.aihubs = load(AIHUB_JSON)

    def test_three_vllm_cards_images_filled(self):
        targets = {'vllm-qwen-7b', 'vllm-qwen2', 'vllm-chatglm4'}
        found = {}
        for entry in self.aihubs:
            if entry.get('name') in targets:
                found[entry['name']] = entry.get('images')
        self.assertEqual(set(found), targets, '缺卡片: %s' % (targets - set(found)))
        for name, images in found.items():
            self.assertEqual(images, VLLM_IMAGE, '%s 卡片 images 应为 vllm 镜像' % name)
            self.assertNotEqual(images, 'xx')

    def test_no_regression_other_cards_untouched(self):
        # 其余卡片不因本批次误改（images 仍为原占位）
        untouched = [e for e in self.aihubs if e.get('name') == 'vllm-chatglm2']
        self.assertEqual(untouched[0].get('images'), 'xx')


if __name__ == '__main__':
    unittest.main()