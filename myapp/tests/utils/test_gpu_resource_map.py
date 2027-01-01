"""国产算力与 vGPU（WP-I）：资源名映射 14 项、小数卡解析与资源转换、0 卡可见性隔离。"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import conf
from myapp.utils import gpu
from myapp.utils.core import get_gpu, check_resource_gpu
from myapp.utils.py.py_k8s import K8s


class TestGpuResourceMap(unittest.TestCase):

    def test_domestic_vendor_resource_names(self):
        expected = {
            'gpu': 'nvidia.com/gpu',
            'mig': 'nvidia.com/mig-1g.5gb',
            'npu310': 'huawei.com/Ascend310',
            'npu310p': 'huawei.com/Ascend310P',
            'npu910': 'huawei.com/Ascend910',
            'vnpu': 'huawei.com/Ascend910-5c.1cpu.16g',
            'dcu': 'hygon.com/dcu',
            'vdcu': 'hygon.com/dcunum',
            'vdcu1': 'hygon.com/dcu-share-30c-16g',
            'mlu370': 'cambricon.com/mlu370',
            'mx': 'metax-tech.com/gpu',
            'xpu': 'kunlunxin.com/xpu',
            'mthread': 'mthreads.com/gpu',
            'gcu': 'enrigin.com.cn/gcu',
        }
        resource_map = conf.get('GPU_RESOURCE_MAP')
        for key, name in expected.items():
            self.assertEqual(resource_map.get(key), name, key)

    def test_get_gpu_vendor_lookup(self):
        self.assertEqual(get_gpu('2(dcu)', None)[2], 'hygon.com/dcu')
        self.assertEqual(get_gpu('1(npu910,910B)')[2], 'huawei.com/Ascend910')
        self.assertEqual(get_gpu('1(mlu370)')[2], 'cambricon.com/mlu370')
        self.assertEqual(get_gpu('1(mx)')[2], 'metax-tech.com/gpu')
        self.assertEqual(get_gpu('1(xpu)')[2], 'kunlunxin.com/xpu')
        self.assertEqual(get_gpu('1(mthread)')[2], 'mthreads.com/gpu')


class TestFractionalGpu(unittest.TestCase):

    def test_parse_fractional(self):
        self.assertEqual(get_gpu('0.5'), (0.5, None, 'nvidia.com/gpu'))
        self.assertEqual(get_gpu('0.5(T4)'), (0.5, 'T4', 'nvidia.com/gpu'))

    def test_reject_out_of_range_fractional(self):
        with self.assertRaises(ValueError):
            get_gpu('1.5')
        with self.assertRaises(ValueError):
            get_gpu('1.25')

    def test_check_resource_gpu_passes_fractional_through(self):
        self.assertEqual(check_resource_gpu('0.5'), '0.5')
        from flask import g
        from myapp import app
        with app.test_request_context():
            g.user = mock.Mock(is_admin=lambda: True)
            self.assertEqual(check_resource_gpu('8'), '8')

    def test_vgpu_drive_type_converts_requests(self):
        with mock.patch.dict(conf, {'VGPU_DRIVE_TYPE': 'vgpu'}):
            self.assertEqual(gpu.fractional_gpu_requests(0.5),
                             {'nvidia.com/gpumem-percentage': '50', 'nvidia.com/gpucores': '50'})
            self.assertEqual(gpu.fractional_pod_annotations(0.5), {})

    def test_mgpu_drive_type_uses_pod_annotation(self):
        with mock.patch.dict(conf, {'VGPU_DRIVE_TYPE': 'mgpu'}):
            self.assertEqual(gpu.fractional_gpu_requests(0.3), {})
            self.assertEqual(gpu.fractional_pod_annotations(0.3),
                             {'tencent.com/vcuda-core-limit': '30'})

    def test_custom_vgpu_resource_name(self):
        with mock.patch.dict(conf, {'VGPU_DRIVE_TYPE': 'custom', 'VGPU_RESOURCE': 'nvidia.com/vgpu'}):
            self.assertEqual(gpu.fractional_gpu_requests(0.5), {'nvidia.com/vgpu': '5.0'})
        with mock.patch.dict(conf, {'VGPU_DRIVE_TYPE': 'custom', 'VGPU_RESOURCE': ''}):
            with self.assertRaises(ValueError):
                gpu.fractional_gpu_requests(0.5)

    def test_vgpu_resource_dict_supported(self):
        with mock.patch.dict(conf, {'VGPU_DRIVE_TYPE': 'vgpu',
                                    'VGPU_RESOURCE': {'vgpu': 'nvidia.com/vgpu'}}):
            self.assertEqual(gpu.vgpu_resource_name(), 'nvidia.com/vgpu')
            self.assertEqual(get_gpu('-1')[2], 'nvidia.com/vgpu')


class TestMakeContainerGpu(unittest.TestCase):

    @staticmethod
    def _container(resource_gpu):
        k8s = object.__new__(K8s)
        k8s.get_gpu = get_gpu
        k8s.get_volume_mounts = lambda volume_mount, username: ([], [])
        return k8s.make_container(
            name='t', command=['x'], args=None, volume_mount='', working_dir='',
            resource_memory='1G', resource_cpu='1', resource_gpu=resource_gpu,
            image_pull_policy='Always', image='img', env={}, privileged=False, username='u')

    def test_zero_gpu_injects_all_visibility_envs(self):
        container = self._container('0')
        env = {e.name: e.value for e in container.env}
        for name, value in gpu.GPU_NONE_ENV:
            self.assertEqual(env.get(name), value)

    def test_fractional_vgpu_sets_percentage_resources(self):
        with mock.patch.dict(conf, {'VGPU_DRIVE_TYPE': 'vgpu'}):
            container = self._container('0.5')
        self.assertEqual(container.resources.requests['nvidia.com/gpumem-percentage'], '50')
        self.assertEqual(container.resources.limits['nvidia.com/gpucores'], '50')
        self.assertNotIn('nvidia.com/gpu', container.resources.requests)

    def test_integer_gpu_unchanged(self):
        container = self._container('2')
        self.assertEqual(container.resources.requests['nvidia.com/gpu'], '2')
        env = {e.name: e.value for e in container.env}
        self.assertNotIn('NVIDIA_VISIBLE_DEVICES', env)


if __name__ == '__main__':
    unittest.main()
