import os
import sys
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_service_pipeline_template.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app
from myapp.views.view_inferenceserving import (
    InferenceService_ModelView_base,
    INFERNENCE_COMMAND,
    INFERNENCE_PORTS,
    INFERNENCE_HEALTH,
    INFERNENCE_ENV,
)

# 官方推理服务-大模型LLM.md 枚举的 11 类 service_type
EXPECTED_TYPES = [
    'serving', 'tfserving', 'torch-server', 'triton-server',
    'ml-server', 'vllm', 'vllm-distributed', 'triton-llm',
    'ollama', 'mindie', 'mindie-distributed',
]


class TestInferenceServiceType(unittest.TestCase):
    def test_choices_contain_all_11_types(self):
        choices = InferenceService_ModelView_base.service_type_choices
        for t in EXPECTED_TYPES:
            self.assertIn(t, choices, f"缺少 service_type 类型 {t}")
        self.assertEqual(len(choices), len(EXPECTED_TYPES))

    def test_choices_no_business_suffix(self):
        choices = InferenceService_ModelView_base.service_type_choices
        for c in choices:
            self.assertNotIn('商业版', c)
            self.assertNotIn('(商业版)', c)

    def test_llm_types_have_command_ports_health_env(self):
        conf = app.config
        for t in ['vllm', 'vllm-distributed', 'triton-llm', 'ollama', 'mindie', 'mindie-distributed']:
            self.assertTrue(INFERNENCE_COMMAND.get(t), f"{t} 缺默认启动命令")
            self.assertTrue(INFERNENCE_PORTS.get(t), f"{t} 缺默认端口")
            self.assertIn(t, conf.get('INFERNENCE_IMAGES', {}), f"{t} 缺镜像镜像清单")
            # LLM 类均为 OpenAI 兼容接口，健康检查指向 /v1/models
            self.assertIn('/v1/models', INFERNENCE_HEALTH.get(t, ''), f"{t} 健康检查应为 /v1/models")

    def test_config_blocks_exist(self):
        conf = app.config
        for key in ['INFERNENCE_IMAGES', 'INFERNENCE_ENV', 'INFERNENCE_PORTS',
                    'INFERNENCE_METRICS', 'INFERNENCE_HEALTH', 'ENABLE_INFERENCE']:
            self.assertIn(key, conf, f"config.py 缺配置键 {key}")
        # ENABLE_INFERENCE 默认空列表 = 全开放
        self.assertEqual(conf.get('ENABLE_INFERENCE', '_MISSING_'), [])

    def test_ollama_env(self):
        conf = app.config
        ollama_env = '\n'.join(conf.get('INFERNENCE_ENV', {}).get('ollama', []))
        self.assertIn('OLLAMA_HOST=0.0.0.0', ollama_env)
        self.assertIn('OLLAMA_MODELS=', ollama_env)


if __name__ == '__main__':
    unittest.main()