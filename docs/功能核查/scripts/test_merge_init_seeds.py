import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE_PATH = os.path.join(HERE, 'merge_init_seeds.py')


def load_module():
    spec = importlib.util.spec_from_file_location('merge_init_seeds', MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MergeInitSeedsTest(unittest.TestCase):
    def test_merge_dict_current_wins_and_adds(self):
        mod = load_module()
        result = mod.merge_dict({'a': {'v': 1}, 'b': {'v': 2}}, {'b': {'v': 99}, 'c': {'v': 3}})
        self.assertEqual(result, {'a': {'v': 1}, 'b': {'v': 2}, 'c': {'v': 3}})

    def test_merge_list_by_uuid_keeps_current_appends_new(self):
        mod = load_module()
        current = [{'uuid': 'u1', 'name': 'a', 'keep': True}]
        history = [{'uuid': 'u1', 'name': 'a-old'}, {'uuid': 'u2', 'name': 'b'}]
        result = mod.merge_list_by_uuid(current, history)
        self.assertEqual(result, [{'uuid': 'u1', 'name': 'a', 'keep': True}, {'uuid': 'u2', 'name': 'b'}])

    def test_merge_list_missing_uuid_raises(self):
        mod = load_module()
        with self.assertRaises(ValueError):
            mod.merge_list_by_uuid([{'uuid': 'u1'}], [{'name': 'no-uuid'}])

    def test_merge_list_current_missing_uuid_raises(self):
        mod = load_module()
        with self.assertRaises(ValueError):
            mod.merge_list_by_uuid([{'name': 'no-uuid'}], [{'uuid': 'u1'}])

    def test_dump_writes_trailing_newline(self):
        import tempfile
        mod = load_module()
        with tempfile.NamedTemporaryFile(suffix='.json', delete=False) as f:
            path = f.name
        try:
            mod.dump(path, {'a': 1})
            with open(path, 'rb') as f:
                content = f.read()
            self.assertTrue(content.endswith(b'\n'))
        finally:
            os.unlink(path)

    def test_cli_merges_three_files_unchanged_current(self):
        src = {
            'init-job-template.json': {'cur': {'a': 1}, 'hist_only': {'b': 2}},
            'init-aihub.json': [{'uuid': 'u1', 'name': 'cur'}, {'uuid': 'u2', 'name': 'new'}],
            'init-service.json': {'cur-svc': {'x': 1}, 'new-svc': {'y': 2}},
        }
        dst = {
            'init-job-template.json': {'cur': {'a': 1}},
            'init-aihub.json': [{'uuid': 'u1', 'name': 'cur', 'extra': 'keep'}],
            'init-service.json': {'cur-svc': {'x': 1}},
        }
        with tempfile.TemporaryDirectory() as tmp:
            src_dir = os.path.join(tmp, 'src')
            dst_dir = os.path.join(tmp, 'dst')
            os.makedirs(src_dir)
            os.makedirs(dst_dir)
            for name, data in src.items():
                with open(os.path.join(src_dir, name), 'w', encoding='utf-8') as f:
                    json.dump(data, f, ensure_ascii=False)
            for name, data in dst.items():
                with open(os.path.join(dst_dir, name), 'w', encoding='utf-8') as f:
                    json.dump(data, f, ensure_ascii=False)
            proc = subprocess.run(
                [sys.executable, '-I', MODULE_PATH, '--src', src_dir, '--dst', dst_dir],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            job = json.load(open(os.path.join(dst_dir, 'init-job-template.json'), encoding='utf-8'))
            aihub = json.load(open(os.path.join(dst_dir, 'init-aihub.json'), encoding='utf-8'))
            service = json.load(open(os.path.join(dst_dir, 'init-service.json'), encoding='utf-8'))
            self.assertEqual(job, {'cur': {'a': 1}, 'hist_only': {'b': 2}})
            self.assertEqual(aihub, [{'uuid': 'u1', 'name': 'cur', 'extra': 'keep'}, {'uuid': 'u2', 'name': 'new'}])
            self.assertEqual(service, {'cur-svc': {'x': 1}, 'new-svc': {'y': 2}})


if __name__ == '__main__':
    unittest.main()
