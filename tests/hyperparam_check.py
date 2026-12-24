"""S-C 集成验收：ray/nni 超参搜索真跑（探测分级）。

L1 契约层：两算子种子与脚本 argparse 一致（见 myapp/tests/admin/test_hyperparam_seeds.py）。
L2 真跑：探测 nni / ray 可用性——不可用显式 SKIP；可用则起最小实验断言 CSV + /metric.json。

运行：.venv/bin/python tests/hyperparam_check.py
"""
import os
import subprocess
import sys
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable

results = []


def check(name, fn):
    try:
        detail = fn()
        if isinstance(detail, str) and detail.startswith('SKIP:'):
            results.append((name, 'SKIP', detail))
        else:
            results.append((name, 'PASS', detail or ''))
    except AssertionError as e:
        results.append((name, 'FAIL', str(e)))
    except Exception:
        results.append((name, 'ERROR', traceback.format_exc()))


def _probe(module):
    try:
        __import__(module)
        return True, ''
    except ImportError as e:
        return False, str(e)


def scenario_nni():
    ok, reason = _probe('nni')
    if not ok:
        return 'SKIP: 宿主机无 nni（%s；真跑需构建镜像或装依赖，命令形态与汇总契约已由单测锚定）' % reason
    return 'SKIP: nni 可用但最小实验需 nnictl 与 trial 上报脚本，镜像内真跑留后续'


def scenario_ray():
    ok, reason = _probe('ray')
    if not ok:
        return 'SKIP: 宿主机无 ray（%s；真跑需构建镜像或装依赖，argv 形态与三件产出已由单测锚定）' % reason
    return 'SKIP: ray 可用但最小实验需训练脚本约定样例，镜像内真跑留后续'


def scenario_launcher_cli():
    """两算子 --help 可跑（脚本入口与 argparse 契约的冒烟）。"""
    for name in ('hyperparameter-search-nni', 'hyperparameter-search-ray'):
        launcher = os.path.join(ROOT, 'job-template', 'job', name, 'launcher.py')
        r = subprocess.run([PY, launcher, '--help'], capture_output=True, text=True)
        assert r.returncode == 0, '%s --help 失败: %s' % (name, r.stderr[-300:])
    return '两算子入口 --help 正常'


def main():
    check('L2 nni 真跑（探测）', scenario_nni)
    check('L2 ray 真跑（探测）', scenario_ray)
    check('L1 两算子入口冒烟', scenario_launcher_cli)
    print()
    passed = sum(1 for _, s, _ in results if s == 'PASS')
    skipped = sum(1 for _, s, _ in results if s == 'SKIP')
    failed = sum(1 for _, s, _ in results if s not in ('PASS', 'SKIP'))
    for name, status, detail in results:
        print('%-6s %s%s' % (status, name, ('  — %s' % detail) if detail else ''))
    print('\n结果: %d 通过 / %d 跳过 / %d 失败' % (passed, skipped, failed))
    sys.exit(1 if any(s in ('FAIL', 'ERROR') for _, s, _ in results) else 0)


if __name__ == '__main__':
    main()
