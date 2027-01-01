"""推荐算子统一执行入口：按 spec.FAMILY 分发，失败显式打印栈并返回非零码。"""
import sys
import traceback


def run_operator(args, spec):
    """执行指定算子的 train/evaluate/predict，并做入参校验。"""
    spec.validate_args(args)
    if spec.FAMILY == 'ranking':
        from rec_common import ctr
        return ctr.run_ctr(args, spec)
    if spec.FAMILY == 'multi_task':
        from rec_common import ctr
        return ctr.run_multitask(args, spec)
    if spec.FAMILY == 'matching':
        from rec_common import matching
        return matching.run_matching(args, spec)
    raise ValueError('未支持的算子家族: %s' % spec.FAMILY)


def main(argv, build_parser, spec):
    """供各目录 launcher.py 调用的主函数。"""
    args = build_parser().parse_args(argv)
    try:
        run_operator(args, spec)
    except Exception as exc:
        # 失败必须可见：完整栈 + 非零退出码，不吞异常
        traceback.print_exc()
        print('算子执行失败: %s' % exc, file=sys.stderr)
        return 1
    print('模型 %s（%s）执行完成' % (spec.MODEL_NAME, args.mode))
    return 0
