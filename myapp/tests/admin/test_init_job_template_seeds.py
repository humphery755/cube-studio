"""init 种子契约测试：锁死本计划对 init-job-template.json / init-service.json 的改造结果。

直接按文件执行：`.venv/bin/python myapp/test_init_job_template_seeds.py`
"""
import json
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
JOB_TEMPLATE_JSON = os.path.join(HERE, '..', '..', 'init', 'init-job-template.json')
SERVICE_JSON = os.path.join(HERE, '..', '..', 'init', 'init-service.json')

DATA_PROCESS_GITPATH = '/job-template/job/data-process'
# 种子 JSON 保持上游名，装载时 replace_git 按 REPOSITORY_ORG（IMAGE_REGISTRY env）替换
DATA_PROCESS_IMAGE = 'ccr.ccs.tencentyun.com/cube-studio/data-process:20261215'
ML_PROCESS_GITPATH = '/job-template/job/ml-process'
ML_PROCESS_IMAGE = 'ccr.ccs.tencentyun.com/cube-studio/ml-process:20261225'

# 23 个特征处理种子键 → launcher 的 --process_type 值
FEATURE_PROCESS_TYPES = {
    'drop-duplicates': 'drop_duplicates',
    'drop-missing': 'drop_high_missing',
    'drop-stablize': 'drop_stablize',
    'fill-missing': 'fill_missing',
    'one-hot': 'one_hot',
    'calculate-metric': 'calculate_metric',
    'outlier-detection': 'outlier_detection',
    'pca': 'pca',
    'calculate-correlation': 'calculate_correlation',
    'feature-combine': 'feature_combine',
    'feature-importance': 'feature_importance',
    'hadamard-multiply': 'hadamard_multiply',
    'union-join-data': 'union_join_data',
    'run-sql': 'run_sql',
    'sort': 'sort',
    'index-process': 'index_process',
    'objective-process': 'objective_process',
    'data-tranform': 'data_tranform',
    'data-split': 'data_split',
    'dimension-reduction': 'dimension_reduction',
    'sample': 'sample',
    'standardize-normalize': 'standardize_normalize',
    'discretization': 'discretization',
}

# 各特征处理算子的专属参数（除公共 --input/--output 外必须存在）
FEATURE_PROCESS_EXTRA_ARGS = {
    'drop-duplicates': {'--subset', '--keep'},
    'drop-missing': {'--threshold', '--columns'},
    'drop-stablize': {'--threshold', '--columns'},
    'fill-missing': {'--strategy', '--fill_value', '--columns'},
    'one-hot': {'--columns', '--drop_first', '--max_categories'},
    'calculate-metric': set(),
    'outlier-detection': {'--method', '--threshold', '--action', '--columns'},
    'pca': {'--n_components', '--columns', '--whiten'},
    'calculate-correlation': {'--method'},
    'feature-combine': {'--expressions'},
    'feature-importance': {'--label', '--method', '--metrics'},
    'hadamard-multiply': set(),
    'union-join-data': {'--mode', '--on', '--how'},
    'run-sql': {'--sql'},
    'sort': {'--by', '--ascending', '--na_position'},
    'index-process': {'--operation', '--name'},
    'objective-process': {'--method', '--columns', '--n_features', '--stat', '--label'},
    'data-tranform': {'--method', '--columns', '--dtype', '--func', '--threshold', '--window', '--degree', '--dct_type', '--inverse', '--norm'},
    'data-split': {'--method', '--delimiter', '--columns', '--test_size', '--n_components'},
    'dimension-reduction': {'--method', '--n_components', '--columns', '--label'},
    'sample': {'--method', '--n', '--frac', '--label', '--random_state'},
    'standardize-normalize': {'--method', '--columns'},
    'discretization': {'--method', '--n_bins', '--columns'},
}

# 14 个传统机器学习种子键 → launcher 的 --algorithm 注册名
ML_ALGORITHMS = {
    'adaboost', 'bayesian', 'decision-tree', 'gbdt', 'knn', 'kmeans', 'lightgbm', 'lr',
    'random-forest', 'random-forest-regression', 'arima', 'ar', 'lda', 'catboost',
}

# 独立规划功能键（ray/nni 分布式超参搜索与单机搜索是不同功能，占位保留）；
# 纯键名拼写变体（hyperparam-*、kmean）是冗余入口，已删除——不减功能≠保留冗余
RESTORED_KEYS = {'hyperparameter-search-ray', 'hyperparameter-search-nni'}
# S3 落地后指向真实算子的键（其余恢复键仍借 ml-process 单机版占位）
REAL_OPERATOR_KEYS = {
    'hyperparameter-search-nni': ('/job-template/job/hyperparameter-search-nni',
                                  'ccr.ccs.tencentyun.com/cube-studio/hyperparameter-search-nni:20261225'),
    'hyperparameter-search-ray': ('/job-template/job/hyperparameter-search-ray',
                                  'ccr.ccs.tencentyun.com/cube-studio/hyperparameter-search-ray:20261224'),
}
DUPLICATE_KEYS_REMOVED = {'hyperparam-search-ray', 'hyperparam-search-nni', 'kmean'}


def load_job_templates():
    with open(JOB_TEMPLATE_JSON, encoding='utf-8') as f:
        return json.load(f)


class JobTemplateSeedsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seeds = load_job_templates()

    def assertGroupArgs(self, entry, group, expected_extra):
        args = entry['job_template_args']
        self.assertIn(group, args, entry['job_template_name'])
        group_args = args[group]
        self.assertIn('--input', group_args)
        self.assertIn('--output', group_args)
        self.assertEqual(expected_extra, set(group_args) - {'--input', '--output'},
                         '%s 的专属参数不符' % entry['job_template_name'])

    def test_json_total_count(self):
        # 163（历史）+ 1（hyperparameter-search 单机搜索新键）- 3（纯键名拼写变体）＝ 161
        # + 1（WP-E 自动学习 automl-train，FLAML 训练模板，2027-01-01 新增）＝ 162
        self.assertEqual(len(self.seeds), 162)

    def test_controlled_seed_args_schema_shapes(self):
        """本计划写入的种子参数必须符合 core.py 的 args schema（终审 C1：曾因脚本错位把 choice/default/require 错填）"""
        controlled = set(FEATURE_PROCESS_TYPES) | ML_ALGORITHMS | RESTORED_KEYS | {'hyperparameter-search', 'sklearn', 'model-evaluation'}
        allowed_types = {'int', 'bool', 'str', 'text', 'enum', 'float', 'multiple', 'dict', 'list', 'file', 'json'}
        for key in controlled:
            self.assertIn(key, self.seeds)
            for group, group_args in (self.seeds[key].get('job_template_args') or {}).items():
                for arg_name, spec in group_args.items():
                    ctx = '%s/%s/%s' % (key, group, arg_name)
                    self.assertIn(spec['type'], allowed_types, ctx)
                    self.assertIsInstance(spec['label'], str, ctx)
                    self.assertTrue(spec['label'], ctx)
                    self.assertIn(spec['require'], (0, 1), '%s require=%r' % (ctx, spec['require']))
                    self.assertIsInstance(spec['choice'], list, '%s choice=%r' % (ctx, spec['choice']))
                    self.assertIsInstance(spec['default'], (str, int, float, bool), '%s default=%r' % (ctx, spec['default']))
                    if spec['type'] == 'enum':
                        self.assertTrue(spec['choice'], ctx)
                        self.assertEqual(spec['default'], spec['choice'][0], ctx)
                    if spec['type'] in ('str', 'int', 'float', 'bool', 'json'):
                        self.assertEqual(spec['choice'], [], ctx)

    def test_dataset_seed_force_update_and_mope_choice(self):
        ds = self.seeds['dataset']
        self.assertTrue(ds['force_update'])
        choice = ds['job_template_args']['数据集导入']['--src_type']['choice']
        self.assertIn('魔塔', choice)
        self.assertIn('huggingface', choice)

    def test_model_download_seed_from_choices_and_force_update(self):
        entry = self.seeds['model-download']
        self.assertTrue(entry.get('force_update'))
        choice = entry['job_template_args']['模型导入']['--from']['choice']
        self.assertEqual(choice, ['模型管理', '推理服务', 'huggingface', '魔塔'])

    def test_data_tranform_seed_dct_method(self):
        entry = self.seeds['data-tranform']
        group = entry['job_template_args']['特征处理']
        self.assertIn('dct', group['--method']['choice'])
        self.assertEqual(group['--dct_type']['type'], 'enum')
        self.assertEqual(group['--dct_type']['choice'], ['2', '1', '3', '4'])
        self.assertEqual(group['--dct_type']['default'], '2')
        self.assertEqual(group['--inverse']['type'], 'bool')
        self.assertEqual(group['--inverse']['default'], False)
        self.assertEqual(group['--norm']['choice'], ['ortho', 'none'])
        self.assertEqual(group['--norm']['default'], 'ortho')

    def test_label_studio_seed_realized(self):
        entry = self.seeds['label-studio']
        self.assertTrue(entry.get('force_update'))
        self.assertEqual(entry['image_name'], 'ccr.ccs.tencentyun.com/cube-studio/label-studio-import:20261225')
        self.assertEqual(entry['gitpath'], '/job-template/job/label-studio-import')
        self.assertEqual(entry['job_template_command'], 'python3 launcher.py')
        self.assertNotIn('商业版', entry['job_template_describe'])
        self.assertNotIn('企业版', entry['job_template_describe'])
        self.assertNotIn('enterprise', entry['job_template_expand'])
        self.assertTrue(entry['job_template_volume'].startswith('/data/k8s/kubeflow'))
        group = entry['job_template_args']['标注对接']
        self.assertEqual(set(group), {'--mode', '--label_studio_host', '--token', '--project_id',
                                      '--dataset_path', '--format', '--export_format',
                                      '--only_annotated', '--save_path'})
        self.assertEqual(group['--mode']['choice'], ['import', 'export'])
        self.assertEqual(group['--token']['default'], '')  # 凭据不入种子
        self.assertEqual(group['--export_format']['choice'][0], 'JSON')
        self.assertEqual(group['--only_annotated']['type'], 'bool')

    def test_model_offline_predict_seed_uses_built_image(self):
        # 种子保持上游名（装载时 replace_git 按 IMAGE_REGISTRY 替换）；与源镜像地址/悬空 gitpath 不可混
        entry = self.seeds['model-offline-predict']
        self.assertTrue(entry.get('force_update'))
        self.assertEqual(entry['image_name'], 'ccr.ccs.tencentyun.com/cube-studio/model_offline_predict:20261225')
        self.assertEqual(entry['gitpath'], '/job-template/job/model_offline_predict')
        self.assertEqual(entry['job_template_expand']['help_url'], '/job-template/job/model_offline_predict')

    def test_datax_import_seed_realized(self):
        entry = self.seeds['datax-import']
        self.assertTrue(entry.get('force_update'))
        self.assertEqual(entry['image_name'], 'ccr.ccs.tencentyun.com/cube-studio/datax:20261225')
        self.assertEqual(entry['gitpath'], '/job-template/job/datax')
        self.assertEqual(entry['job_template_command'], 'python start.py')
        self.assertNotIn('商业版', entry['job_template_describe'])
        self.assertNotIn('企业版', entry['job_template_describe'])
        self.assertNotIn('enterprise', entry['job_template_expand'])
        group = entry['job_template_args']['数据导入']
        self.assertEqual(set(group), {'--db_type', '--host', '--database', '--table',
                                      '--query_sql', '--columns', '--username', '--password', '--save_path'})
        self.assertEqual(group['--db_type']['choice'], ['mysql', 'postgresql', 'clickhouse'])
        self.assertEqual(group['--db_type']['default'], 'mysql')
        self.assertEqual(group['--save_path']['default'], '/mnt/{{creator}}/pipeline/example/datax-import/data-export.csv')

    def test_feature_process_seeds_point_to_real_operator(self):
        for key, process_type in FEATURE_PROCESS_TYPES.items():
            self.assertIn(key, self.seeds)
            entry = self.seeds[key]
            self.assertTrue(entry.get('force_update'), key)
            self.assertEqual(entry['gitpath'], DATA_PROCESS_GITPATH, key)
            self.assertEqual(entry['image_name'], DATA_PROCESS_IMAGE, key)
            self.assertEqual(entry['job_template_command'], 'python3 launcher.py --process_type %s' % process_type, key)
            self.assertNotIn('商业版', entry['job_template_describe'], key)
            self.assertNotIn('企业版', entry['job_template_describe'], key)
            self.assertGroupArgs(entry, '特征处理', FEATURE_PROCESS_EXTRA_ARGS[key])
            self.assertEqual(entry['job_template_expand'].get('help_url'), DATA_PROCESS_GITPATH, key)

    def test_ml_process_seeds_point_to_real_operator(self):
        for key in ML_ALGORITHMS:
            self.assertIn(key, self.seeds)
            entry = self.seeds[key]
            self.assertTrue(entry.get('force_update'), key)
            self.assertEqual(entry['gitpath'], ML_PROCESS_GITPATH, key)
            self.assertEqual(entry['image_name'], ML_PROCESS_IMAGE, key)
            self.assertEqual(entry['job_template_command'], 'python3 launcher.py', key)
            self.assertNotIn('商业版', entry['job_template_describe'], key)
            self.assertNotIn('企业版', entry['job_template_describe'], key)
            algorithm = key.replace('-', '_')
            self.assertEqual(entry['job_template_args']['机器学习']['--algorithm']['choice'], [algorithm], key)
            self.assertIn('--train_data', entry['job_template_args']['机器学习'])

    def test_hyperparameter_search_seed(self):
        entry = self.seeds['hyperparameter-search']
        self.assertEqual(entry['job_template_old_names'], ['hyperparameter-search-ray'])
        self.assertTrue(entry['force_update'])
        self.assertEqual(entry['job_template_command'], 'python3 launcher.py --mode search')
        ml_args = entry['job_template_args']['机器学习']
        self.assertEqual(ml_args['--mode']['choice'], ['search'])
        self.assertIn('--param_grid', ml_args)
        self.assertNotIn('商业版', entry['job_template_describe'])

    def test_restored_keys_point_to_real_operator(self):
        for key in RESTORED_KEYS:
            self.assertIn(key, self.seeds, '%s 应存在（独立规划功能的占位不清理）' % key)
            entry = self.seeds[key]
            self.assertTrue(entry.get('force_update'), key)
            if key in REAL_OPERATOR_KEYS:
                gitpath, image = REAL_OPERATOR_KEYS[key]
                self.assertEqual(entry['gitpath'], gitpath, key)
                self.assertEqual(entry['image_name'], image, key)
                self.assertEqual(entry['job_template_command'], 'python3 launcher.py', key)
            else:
                self.assertEqual(entry['gitpath'], ML_PROCESS_GITPATH, key)
                self.assertEqual(entry['image_name'], ML_PROCESS_IMAGE, key)
                self.assertEqual(entry['job_template_command'], 'python3 launcher.py --mode search', key)

    def test_duplicate_key_variants_removed(self):
        for key in DUPLICATE_KEYS_REMOVED:
            self.assertNotIn(key, self.seeds, '纯键名变体 %s 属冗余入口，应删除（不减功能≠保留冗余）' % key)

    def test_sklearn_and_model_evaluation_point_to_ml_process(self):
        sklearn = self.seeds['sklearn']
        self.assertEqual(sklearn['gitpath'], ML_PROCESS_GITPATH)
        self.assertEqual(sklearn['image_name'], ML_PROCESS_IMAGE)
        self.assertTrue(sklearn['force_update'])
        evaluation = self.seeds['model-evaluation']
        self.assertEqual(evaluation['gitpath'], ML_PROCESS_GITPATH)
        self.assertEqual(evaluation['image_name'], ML_PROCESS_IMAGE)
        self.assertEqual(evaluation['job_template_command'], 'python3 launcher.py --mode evaluate')
        self.assertTrue(evaluation['force_update'])

    def test_ray_sklearn_gitpath_matches_directory(self):
        self.assertEqual(self.seeds['ray-sklearn']['gitpath'], '/job-template/job/ray_sklearn')

    def test_distributed_framework_seeds_realized(self):
        repo = os.path.join(HERE, '..', '..', '..')
        expected = {
            'horovod': ('ccr.ccs.tencentyun.com/cube-studio/horovod:20261225', 'python start.py',
                        'horovod', 'start.py'),
            'mxnet': ('ccr.ccs.tencentyun.com/cube-studio/mxnet:20261225', 'python3 launcher.py',
                      'mxnet', 'launcher.py'),
            'paddlejob': ('ccr.ccs.tencentyun.com/cube-studio/paddle:20261225', 'python3 launcher.py',
                          'paddle', 'launcher.py'),
        }
        for key, (image, command, directory, script) in expected.items():
            entry = self.seeds[key]
            self.assertTrue(entry.get('force_update'), key)
            self.assertEqual(entry['image_name'], image, key)
            self.assertEqual(entry['job_template_command'], command, key)
            self.assertNotIn('商业版', entry['job_template_describe'], key)
            with open(os.path.join(repo, 'job-template', 'job', directory, script),
                      encoding='utf-8') as f:
                source = f.read()
            declared = set(re.findall(r"add_argument\('(--[a-zA-Z0-9_-]+)'", source))
            group = entry['job_template_args']['分布式训练']
            self.assertEqual(set(group), declared, key)
            for arg, spec in group.items():
                self.assertTrue(spec['label'], '%s/%s' % (key, arg))
                self.assertIn(spec['require'], (0, 1), '%s/%s' % (key, arg))
                self.assertIsInstance(spec['choice'], list, '%s/%s' % (key, arg))
                self.assertIsInstance(spec['default'], (str, int, float, bool),
                                      '%s/%s' % (key, arg))


class ServiceSeedsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(SERVICE_JSON, encoding='utf-8') as f:
            cls.seeds = json.load(f)

    def test_tensorboard_service_seed(self):
        self.assertIn('tensorboard', self.seeds)
        entry = self.seeds['tensorboard']
        self.assertEqual(entry['image_name'], 'tensorflow/tensorflow:2.15.0')
        self.assertEqual(entry['ports'], '6006')
        self.assertIn('tensorboard --logdir', entry['command'])
        self.assertEqual(len(self.seeds), 14)


if __name__ == '__main__':
    unittest.main()
