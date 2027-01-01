import os
import sys
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_view_cluster.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from unittest import mock

from flask import g
from myapp import app, conf
from myapp.utils.py.py_k8s import K8s
from myapp.views.view_storage import storage_volume_entry, STORAGE_TYPE_CHOICES, Storage_ModelView


def _volume_names(volumes):
    return [v["name"] for v in volumes]


class TestGetVolumeMountsNfs(unittest.TestCase):
    """py_k8s.get_volume_mounts 补 (nfs) 卷语法（job-template 客户端 NFS 分支移植）。"""

    def test_nfs_volume_syntax_builds_nfs_volume(self):
        volumes, mounts = K8s.get_volume_mounts("10.0.0.1/data(nfs):/mnt/nfs", "user1")
        nfs = [v for v in volumes if "nfs" in v]
        self.assertEqual(len(nfs), 1)
        self.assertEqual(nfs[0]["nfs"], {"server": "10.0.0.1", "path": "/data"})
        self.assertEqual(mounts[0]["mountPath"], "/mnt/nfs")
        self.assertEqual(mounts[0]["name"], nfs[0]["name"])

    def test_nfs_volume_name_is_normalized(self):
        # 卷名：/ _ . 统一转 - 且小写，与 pvc 分支同约定
        volumes, mounts = K8s.get_volume_mounts("10.0.0.1/export_Data.1(nfs):/mnt/x", "user1")
        name = volumes[0]["name"]
        self.assertNotIn("_", name)
        self.assertNotIn(".", name)
        self.assertNotIn("/", name)
        self.assertEqual(name, name.lower())

    def test_nfs_coexists_with_pvc_and_fixed_mounts(self):
        volumes, mounts = K8s.get_volume_mounts(
            "10.0.0.1/data(nfs):/mnt/nfs,kubeflow-user-workspace(pvc):/mnt", "user1")
        kinds = {"nfs": 0, "pvc": 0}
        for v in volumes:
            if "nfs" in v:
                kinds["nfs"] += 1
            if "persistentVolumeClaim" in v:
                kinds["pvc"] += 1
        self.assertEqual(kinds["nfs"], 1)
        self.assertEqual(kinds["pvc"], 1)
        # 固定挂载仍在：/etc/localtime 与 /dev/shm
        mount_paths = {m["mountPath"] for m in mounts}
        self.assertIn("/etc/localtime", mount_paths)
        self.assertIn("/dev/shm", mount_paths)

    def test_pvc_paths_unchanged(self):
        # 既有 pvc 分支行为不变（回归）
        volumes, mounts = K8s.get_volume_mounts("kubeflow-user-workspace(pvc):/mnt", "user1")
        pvc = [v for v in volumes if "persistentVolumeClaim" in v][0]
        self.assertEqual(pvc["persistentVolumeClaim"]["claimName"], "kubeflow-user-workspace")
        self.assertEqual(mounts[0]["subPath"], "user1")


class TestStorageVolumeEntry(unittest.TestCase):

    def test_pvc_entry_uses_pvc_share_syntax(self):
        from types import SimpleNamespace
        entry = storage_volume_entry(SimpleNamespace(
            name="team-data", type="pvc", server="", path="", mount_path=""))
        self.assertEqual(entry, "team-data(pvc-share):/mnt/team-data")

    def test_nfs_entry_uses_nfs_syntax(self):
        from types import SimpleNamespace
        entry = storage_volume_entry(SimpleNamespace(
            name="team-nfs", type="nfs", server="10.0.0.1", path="/data", mount_path=""))
        self.assertEqual(entry, "10.0.0.1/data(nfs):/mnt/team-nfs")

    def test_mount_path_respected_when_set(self):
        from types import SimpleNamespace
        entry = storage_volume_entry(SimpleNamespace(
            name="team-nfs", type="nfs", server="10.0.0.1", path="/data", mount_path="/data/share"))
        self.assertEqual(entry, "10.0.0.1/data(nfs):/data/share")

    def test_nfs_entry_requires_server_and_path(self):
        from types import SimpleNamespace
        with self.assertRaises(ValueError):
            storage_volume_entry(SimpleNamespace(
                name="bad", type="nfs", server="", path="/data", mount_path=""))
        with self.assertRaises(ValueError):
            storage_volume_entry(SimpleNamespace(
                name="bad", type="nfs", server="10.0.0.1", path="", mount_path=""))


class TestStorageTypeChoices(unittest.TestCase):

    def test_all_storage_types_present(self):
        # L38-2（2027-01-01 改判）：cfs/oss/cos/nas/glusterfs/cephfs/s3 经 CSI StorageClass 制备，全部进 choices
        types = [c[0] for c in STORAGE_TYPE_CHOICES]
        self.assertEqual(sorted(types), sorted(["pvc", "nfs", "cfs", "oss", "cos", "nas", "glusterfs", "cephfs", "s3"]))

    def test_csi_entry_uses_storage_pvc_syntax(self):
        # CSI 类型卷条目：{name}(storage):{mount}（claimName=存储盘名，卷由 CSI 动态制备）
        from types import SimpleNamespace
        for t in ("cfs", "oss", "cos", "nas", "glusterfs", "cephfs", "s3"):
            entry = storage_volume_entry(SimpleNamespace(
                name="team-%s" % t, type=t, server="", path="", mount_path=""))
            self.assertEqual(entry, "team-%s(storage):/mnt/team-%s" % (t, t))


class TestStorageBindProject(unittest.TestCase):

    def _mk_project(self, name="team-a", expand='{"org": "ai"}'):
        from myapp.models.model_team import Project
        return Project(name=name, describe="d", type="org", expand=expand)

    def test_bind_appends_volume_mount_to_project_expand(self):
        project = self._mk_project()
        storage = mock.Mock()
        storage.name = "team-data"
        storage.type = "pvc"
        storage.server = ""
        storage.path = ""
        storage.mount_path = ""
        from myapp.views import view_storage
        view_storage._bind_project(project, storage)
        expand = mock.patch  # noqa 占位避免误删
        import json
        vol = json.loads(project.expand)["volume_mount"]
        self.assertIn("team-data(pvc-share):/mnt/team-data", vol)

    def test_bind_is_idempotent(self):
        project = self._mk_project(expand='{"volume_mount": "team-data(pvc-share):/mnt/team-data"}')
        storage = mock.Mock()
        storage.name = "team-data"
        storage.type = "pvc"
        storage.server = ""
        storage.path = ""
        storage.mount_path = ""
        from myapp.views import view_storage
        view_storage._bind_project(project, storage)
        import json
        vol = json.loads(project.expand)["volume_mount"]
        self.assertEqual(vol.count("team-data(pvc-share):/mnt/team-data"), 1)

    def test_bind_preserves_existing_expand_keys(self):
        project = self._mk_project(expand='{"org": "ai", "volume_mount": "x(pvc-share):/x"}')
        storage = mock.Mock()
        storage.name = "team-data"
        storage.type = "pvc"
        storage.server = ""
        storage.path = ""
        storage.mount_path = ""
        from myapp.views import view_storage
        view_storage._bind_project(project, storage)
        import json
        expand = json.loads(project.expand)
        self.assertEqual(expand["org"], "ai")
        self.assertIn("x(pvc-share):/x", expand["volume_mount"])
        self.assertIn("team-data(pvc-share):/mnt/team-data", expand["volume_mount"])

    def test_bind_action_denies_non_admin(self):
        storage = mock.Mock()
        storage.name = "team-data"
        storage.type = "pvc"
        with app.test_request_context(json={"projects": ["team-a"]}):
            g.user = mock.Mock()
            g.user.is_admin.return_value = False
            with mock.patch("myapp.views.view_storage.db") as db_mock:
                res = Storage_ModelView().bind_project([storage])
            self.assertFalse(res["ok"])
            db_mock.session.query.assert_not_called()


if __name__ == '__main__':
    unittest.main()