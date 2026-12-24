"""vision-process/model_convert 种子契约：参数名与脚本 argparse 一致（零依赖源码解析）。

运行：.venv/bin/python myapp/tests/admin/test_vision_convert_seeds.py
"""
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
SEEDS = os.path.join(ROOT, 'myapp', 'init', 'init-job-template.json')
VISION_DIR = os.path.join(ROOT, 'job-template', 'job', 'vision-process')
CONVERT_DIR = os.path.join(ROOT, 'job-template', 'job', 'model_convert')

VISION_DEAL = ['vision-image-blur', 'vision-image-resize', 'vision-image-normalize',
               'vision-image-cropping', 'vision-image-equalize', 'vision-image-cvtcolor',
               'vision-image-augmentation']


def _script_args(script_path):
    """脚本源码里 argparse 声明的全部 --参数名。"""
    source = open(script_path, encoding='utf-8').read()
    return set(re.findall(r"add_argument\('(--[a-zA-Z0-9_-]+)'", source))


class SeedContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.load(open(SEEDS, encoding='utf-8'))

    def test_all_nine_force_update_with_real_image(self):
        names = VISION_DEAL + ['vision-quality-assessment', 'model-convert']
        for name in names:
            entry = self.data[name]
            self.assertTrue(entry.get('force_update'), '%s 缺 force_update' % name)
            self.assertRegex(entry['image_name'], r'ccr\.ccs\.tencentyun\.com/cube-studio/(vision-process|model-convert):\d{8}')
            self.assertIn('镜像需先执行 build.sh 构建推仓', entry['job_template_describe'], name)

    def test_vision_deal_commands_and_arg_names(self):
        declared = _script_args(os.path.join(VISION_DIR, 'launcher.py'))
        for name in VISION_DEAL:
            entry = self.data[name]
            m = re.search(r'--deal_type (\w+)', entry['job_template_command'])
            self.assertIsNotNone(m, '%s command 未固化 deal_type' % name)
            self.assertTrue(entry['job_template_command'].startswith('python3 launcher.py'), name)
            schema = entry['job_template_args']['图像处理']
            for arg in schema:
                self.assertIn(arg, declared, '%s 的参数 %s 不在 launcher argparse 中' % (name, arg))
            self.assertEqual(m.group(1), name.rsplit('-', 1)[-1], name)

    def test_quality_assessment_args(self):
        entry = self.data['vision-quality-assessment']
        self.assertEqual(entry['job_template_command'], 'python3 image-data-check.py')
        declared = _script_args(os.path.join(VISION_DIR, 'image-data-check.py'))
        for arg in entry['job_template_args']['质量评估']:
            self.assertIn(arg, declared, '参数 %s 不在 image-data-check argparse 中' % arg)

    def test_model_convert_args(self):
        entry = self.data['model-convert']
        self.assertEqual(entry['job_template_command'], 'python3 start.py')
        declared = _script_args(os.path.join(CONVERT_DIR, 'start.py'))
        for arg in entry['job_template_args']['模型转换']:
            self.assertIn(arg, declared, '参数 %s 不在 start.py argparse 中' % arg)

    def test_cvtcolor_describe_excludes_unsupported_spaces(self):
        describe = self.data['vision-image-cvtcolor']['job_template_describe']
        self.assertNotIn('hsv 可用', describe)
        self.assertIn('bgr/hsv', describe)


if __name__ == '__main__':
    unittest.main()
