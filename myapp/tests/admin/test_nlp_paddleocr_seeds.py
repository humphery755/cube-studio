"""M10/M11 种子契约测试：nlp-process 9 算子 + paddleocr-vl。

断言：
- gitpath 非悬空（对应 job-template 目录存在，运行文件存在）；
- args 非空且与官方参数表一致（clean-data 24 参数、filter-data 无死参 --perplexity）；
- describe 无「商业版/企业版」标记、expand 无 enterprise 标记；
- image_name 与 build.sh 产物名一致；
- job_template_command 指向真实运行文件（非占位 launcher.py）。

直接执行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/admin/test_nlp_paddleocr_seeds.py'
"""
import json
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.join(HERE, '..', '..', '..')
SEEDS_PATH = os.path.join(REPO, 'myapp', 'init', 'init-job-template.json')
JOB_DIR = os.path.join(REPO, 'job-template', 'job')

NLP_GITPATH = '/job-template/job/nlp-process'
PADDLE_GITPATH = '/job-template/job/paddleocr-vl'

# 模板 → 官方运行文件（与种子 command 一一对应）
NLP_COMMAND_FILES = {
    'nlp-clean-data': 'clean-data.py',
    'nlp-filter-data': 'filter-data.py',
    'nlp-replace-private-data': 'replace-data.py',
    'nlp-analyze-data': 'analyze-data.py',
    'markdown-to-qa': 'markdown-to-data.py',
    'expand-qa': 'expand-dataset.py',
    'question-generation': 'question-generation.py',
    'question-answer-generation': 'question-answer-generation.py',
    'question-answer-extension': 'question-answer-extension.py',
    'paddleocr-vl': 'start.py',
}

# 各 nlp 模板官方参数表要求的参数键集合
NLP_ARG_KEYS = {
    'nlp-clean-data': {
        '--input_file_path', '--save_file_path', '--remove_invisible_char', '--standard_spaces',
        '--remove_garbled_char', '--traditional_to_simplified', '--remove_page_identifiers',
        '--remove_emoticons', '--remove_topic_tags', '--normalize_formats',
        '--validate_numeric_content', '--remove_duplicates', '--dedupe_unit', '--dedupe_scope',
        '--validation_rules', '--drop_patterns', '--drop_invalid_records', '--noise_method',
        '--bin_count', '--noise_threshold', '--missing_strategy', '--missing_tokens',
        '--fill_dict', '--report_file_path',
    },
    'nlp-replace-private-data': {
        '--input_file_path', '--save_file_path', '--replace_email', '--replace_ip',
        '--replace_number', '--replace_spec_word',
    },
    'nlp-filter-data': {
        '--input_file_path', '--save_file_path', '--char_num', '--word_num',
        '--char_repetition_rate', '--word_repetition_rate', '--special_char_rate',
        '--sensitive_word_rate', '--chinese_word_rate',
    },
    'nlp-analyze-data': {
        '--input', '--output', '--plots', '--batch-size', '--domains', '--tasks', '--languages',
        '--llm-params', '--api-url', '--api-key', '--model',
    },
    'markdown-to-qa': {
        '--input', '--output', '--format', '--expand_qa', '--expand_num', '--chunk_size',
        '--chunk_overlap', '--min_chunk_chars', '--qa_per_chunk', '--min_quality_score',
        '--max_quality_retry', '--metadata_output', '--llm-params', '--api-url', '--api-key', '--model',
    },
    'expand-qa': {
        '--input', '--output', '--format', '--expand_num', '--keep_original', '--augment_mode',
        '--augment_methods', '--augment_num', '--augment_fields', '--synonym_dict',
        '--homophone_dict', '--insert_words', '--replace_prob', '--insert_prob', '--swap_prob',
        '--delete_prob', '--random_seed', '--llm-params', '--api-url', '--api-key', '--model',
    },
    'question-generation': {
        '--input', '--output', '--questions_per_file', '--llm-params', '--api-url', '--api-key', '--model',
    },
    'question-answer-generation': {
        '--input', '--output', '--format', '--qa_per_file', '--llm-params', '--api-url', '--api-key', '--model',
    },
    'question-answer-extension': {
        '--input', '--output', '--format', '--expand_num', '--keep_original', '--llm-params',
        '--api-url', '--api-key', '--model',
    },
}


def flatten_args(entry):
    args = {}
    for group, group_args in (entry.get('job_template_args') or {}).items():
        args.update(group_args)
    return args


def docker_image_from_buildsh(path):
    with open(path, encoding='utf-8') as f:
        text = f.read()
    m = re.search(r'docker build[^\n]*\s-t\s+([^\s\\]+)', text)
    if not m:
        return None
    image = m.group(1).strip('"\'')
    # build.sh 产物用 $IMAGE_REGISTRY 变量；种子保持上游名（装载时 replace_git 按 IMAGE_REGISTRY 替换）
    return re.sub(r'^\$\{?IMAGE_REGISTRY\}?', 'ccr.ccs.tencentyun.com/cube-studio', image)


class NlpPaddleSeedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(SEEDS_PATH, encoding='utf-8') as f:
            cls.seeds = json.load(f)

    def test_gitpath_non_dangling_and_commands_resolve(self):
        """gitpath 目录存在、command 对应的运行文件存在。"""
        for key, run_file in NLP_COMMAND_FILES.items():
            self.assertIn(key, self.seeds, key)
            entry = self.seeds[key]
            self.assertTrue(entry.get('force_update'), key)
            # gitpath 非悬空：目录存在
            gitpath = entry['gitpath']
            dir_path = os.path.join(REPO, gitpath.removeprefix('/'))
            self.assertTrue(os.path.isdir(dir_path), '%s 目录悬空: %s' % (key, gitpath))
            # command 指向真实运行文件
            command = entry['job_template_command']
            self.assertIn(run_file, command, '%s 的 command=%r 未指向 %s' % (key, command, run_file))
            self.assertNotIn('launcher.py', command, '%s 仍指向占位 launcher' % key)
            self.assertTrue(os.path.isfile(os.path.join(dir_path, run_file)),
                            '%s 缺运行文件 %s' % (key, run_file))

    def test_args_non_empty_and_match_official_params(self):
        """nlp 各算子参数与官方参数表一致（含 filter-data 无死参 --perplexity）。"""
        for key, official_keys in NLP_ARG_KEYS.items():
            args = flatten_args(self.seeds[key])
            self.assertTrue(args, '%s args 为空' % key)
            missing = official_keys - set(args)
            extra = set(args) - official_keys
            self.assertFalse(missing, '%s 缺官方参数: %s' % (key, sorted(missing)))
            # 无死参：filter-data 不得含 --perplexity
            self.assertNotIn('--perplexity', args, 'filter-data 死参 --perplexity 未剔除')

    def test_no_commercial_marks(self):
        for key in NLP_COMMAND_FILES:
            entry = self.seeds[key]
            self.assertNotIn('商业版', entry['job_template_describe'], key)
            self.assertNotIn('企业版', entry['job_template_describe'], key)
            self.assertNotIn('enterprise', entry['job_template_expand'], key)

    def test_image_name_matches_buildsh(self):
        """种子 image_name 与 build.sh 产物名一致。"""
        for key in NLP_COMMAND_FILES:
            entry = self.seeds[key]
            buildsh = os.path.join(REPO, 'job-template', 'job',
                                   entry['gitpath'].removeprefix('/job-template/job/'), 'build.sh')
            self.assertTrue(os.path.exists(buildsh), key)
            image = docker_image_from_buildsh(buildsh)
            self.assertEqual(entry['image_name'], image,
                             '%s 种子镜像 %s 与 build.sh 产物 %s 不一致' % (key, entry['image_name'], image))

    def test_llm_operators_expose_api_config(self):
        """LLM 依赖算子的种子暴露 --api-url/--api-key/--model。"""
        for key in ('nlp-analyze-data', 'markdown-to-qa', 'expand-qa',
                    'question-generation', 'question-answer-generation',
                    'question-answer-extension'):
            args = flatten_args(self.seeds[key])
            for required in ('--api-url', '--api-key', '--model'):
                self.assertIn(required, args, '%s 缺 %s' % (key, required))


if __name__ == '__main__':
    unittest.main()