import os
import sys
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_view_cluster.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import conf
from myapp.utils.core import get_gpu

# G2-4 回归核心：get_gpu 语义扩展（-1 共享 / 厂商,卡型）后，非负整数旧路径行为必须不变
GPU_MAP = {'nvidia': 'nvidia.com/gpu', 'ascend': 'huawei.com/Ascend910',
           'cambricon': 'cambricon.com/mlu', 'gcu': 'gcu.com/all'}


class TestGetGpuOldPathRegression(unittest.TestCase):
    """非负整数旧路径回归：签名/语义扩展后行为不变。"""

    def test_zero(self):
        with mock_conf({'GPU_RESOURCE_MAP': GPU_MAP}):
            self.assertEqual(get_gpu("0"), (0, None, 'nvidia.com/gpu'))

    def test_positive_integer(self):
        with mock_conf({'GPU_RESOURCE_MAP': GPU_MAP}):
            self.assertEqual(get_gpu("2"), (2, None, 'nvidia.com/gpu'))

    def test_integer_with_card_type(self):
        with mock_conf({'GPU_RESOURCE_MAP': GPU_MAP}):
            self.assertEqual(get_gpu("2(V100)"), (2, 'V100', 'nvidia.com/gpu'))

    def test_integer_with_chinese_paren_card_type(self):
        with mock_conf({'GPU_RESOURCE_MAP': GPU_MAP}):
            self.assertEqual(get_gpu("1（A100）"), (1, 'A100', 'nvidia.com/gpu'))

    def test_empty(self):
        with mock_conf({'GPU_RESOURCE_MAP': GPU_MAP}):
            self.assertEqual(get_gpu(""), (0, None, 'nvidia.com/gpu'))

    def test_explicit_nvidia_vendor_still_nvidia_resource(self):
        with mock_conf({'GPU_RESOURCE_MAP': GPU_MAP}):
            self.assertEqual(get_gpu("1(nvidia,V100)"), (1, 'V100', 'nvidia.com/gpu'))


class TestGetGpuSharedMode(unittest.TestCase):

    def test_minus_one_returns_shared(self):
        with mock_conf({'GPU_RESOURCE_MAP': GPU_MAP}):
            self.assertEqual(get_gpu("-1"), (-1, None, 'nvidia.com/gpu'))


class TestGetGpuVendorMap(unittest.TestCase):

    def test_ascend_vendor_maps_resource_name(self):
        with mock_conf({'GPU_RESOURCE_MAP': GPU_MAP}):
            gpu_num, gpu_type, resource_name = get_gpu("2(ascend,910B)")
        self.assertEqual(gpu_num, 2)
        self.assertEqual(gpu_type, '910B')
        self.assertEqual(resource_name, 'huawei.com/Ascend910')

    def test_cambricon_vendor_maps_resource_name(self):
        with mock_conf({'GPU_RESOURCE_MAP': GPU_MAP}):
            gpu_num, gpu_type, resource_name = get_gpu("1(cambricon,mlu290)")
        self.assertEqual(resource_name, 'cambricon.com/mlu')
        self.assertEqual(gpu_type, 'MLU290')

    def test_unknown_vendor_raises_explicitly(self):
        with mock_conf({'GPU_RESOURCE_MAP': GPU_MAP}):
            with self.assertRaises(ValueError):
                get_gpu("1(amd,mi300)")

    def test_vgpu_resource_used_in_shared_mode(self):
        with mock_conf({'GPU_RESOURCE_MAP': GPU_MAP, 'VGPU_RESOURCE': 'nvidia.com/gpu.mig'}):
            gpu_num, gpu_type, resource_name = get_gpu("-1")
        self.assertEqual(gpu_num, -1)
        self.assertEqual(resource_name, 'nvidia.com/gpu.mig')


def mock_conf(overrides):
    from unittest import mock
    return mock.patch.dict(conf, overrides)


if __name__ == '__main__':
    unittest.main()