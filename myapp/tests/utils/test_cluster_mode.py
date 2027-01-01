"""集群模式（WP-I）：边缘集群 / Serverless 集群类型与 pod 适配。"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import conf
from myapp.utils import gpu
from myapp.views.view_node import NODE_LABEL_KEYS

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


class TestClusterType(unittest.TestCase):

    def test_cluster_type_defaults_standard(self):
        with mock.patch.dict(conf, {'CLUSTERS': {'dev': {'NAME': 'dev'}}}):
            self.assertEqual(gpu.cluster_type('dev'), 'standard')
            self.assertEqual(gpu.cluster_type('missing'), 'standard')

    def test_cluster_type_reads_config(self):
        with mock.patch.dict(conf, {'CLUSTERS': {'edge1': {'CLUSTER_TYPE': 'edge'},
                                                 'srv': {'CLUSTER_TYPE': 'Serverless'}}}):
            self.assertEqual(gpu.cluster_type('edge1'), 'edge')
            self.assertEqual(gpu.cluster_type('srv'), 'serverless')

    def test_serverless_pod_overrides(self):
        clusters = {'srv': {'CLUSTER_TYPE': 'serverless'}, 'dev': {'CLUSTER_TYPE': 'standard'}}
        with mock.patch.dict(conf, {'CLUSTERS': clusters,
                                    'SERVERLESS_TOLERATIONS': [{'key': 'virtual-kubelet.io/provider', 'effect': 'NoSchedule'}],
                                    'SERVERLESS_ANNOTATIONS': {'k': 'v'}}):
            tolerations, annotations = gpu.serverless_pod_overrides('srv')
            self.assertEqual(len(tolerations), 1)
            self.assertEqual(tolerations[0]['operator'], 'Exists')
            self.assertEqual(annotations, {'k': 'v'})
            self.assertEqual(gpu.serverless_pod_overrides('dev'), ([], {}))


class TestEdgeArtifacts(unittest.TestCase):

    def test_edge_label_whitelist(self):
        for key in ('serving', 'notebook', 'gpu', 'cpu', 'node-role.kubernetes.io/edge'):
            self.assertIn(key, NODE_LABEL_KEYS)

    def test_edge_manifests_exist(self):
        for rel in ('install/kubernetes/edge/README.md', 'install/kubernetes/edge/cloudcore.yaml',
                    'install/kubernetes/edge/fix_edge_label.sh', 'install/kubernetes/edge/edge-node-prep.sh'):
            self.assertTrue(os.path.exists(os.path.join(ROOT, rel)), rel)

    def test_fix_edge_label_sets_empty_value(self):
        with open(os.path.join(ROOT, 'install/kubernetes/edge/fix_edge_label.sh'), encoding='utf-8') as f:
            text = f.read()
        self.assertIn('node-role.kubernetes.io/edge= --overwrite', text)
        self.assertNotIn('node-role.kubernetes.io/edge=true', text)


if __name__ == '__main__':
    unittest.main()
